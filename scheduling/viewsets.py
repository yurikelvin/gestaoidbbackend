"""Viewsets e views do módulo de escalas.

A autorização é aplicada aqui, no servidor: papéis de igreja leem a visão
ampla; a liderança de departamento lê e edita apenas no seu escopo; ADMIN
passa. Toda negação é auditada. Nenhum payload de leitura inclui telefone,
e-mail, CPF ou motivo de ausência.
"""
from django.http import HttpResponse
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import AuditEvent

from scheduling.exceptions import ActiveChurchRequired, ScopeDenied
from scheduling.models import Activity, Department, ExportSnapshot, Scale
from scheduling.permissions import (
    can_read_church,
    get_visible_activity_queryset,
    get_visible_departments,
    require_activity_manage,
    require_activity_read,
    require_create_activity,
    require_department_scope,
)
from scheduling.serializers import (
    ActivityDetailSerializer,
    ActivityWriteSerializer,
    ExportPreviewSerializer,
    OverviewSerializer,
    get_active_church,
)
from scheduling.services import audit
from scheduling.services.alerts import (
    build_activity_detail,
    build_overview,
    load_activity_rows,
)
from scheduling.services.calendar import month_start_from_value
from scheduling.services.exports import (
    build_export,
    build_pdf,
    build_preview_payload,
    build_text,
    record_export,
)


def _parse_month(request):
    raw = request.query_params.get('month')
    if not raw:
        raise ValidationError({
            'month': 'Informe o mês no formato AAAA-MM.',
        })
    try:
        return month_start_from_value(raw)
    except ValueError as exc:
        raise ValidationError({
            'month': 'Informe o mês no formato AAAA-MM.',
        }) from exc


def _parse_department_id(raw):
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError({
            'department': 'Informe um departamento válido.',
        }) from exc


def _record_scope_denied(user, church, request, entity_id=None):
    audit.record_event(
        action=AuditEvent.Action.SCHEDULE_ACCESS_DENIED,
        result=AuditEvent.Result.DENIED,
        actor=user,
        church=church,
        entity_type=(
            AuditEvent.EntityType.DEPARTMENT
            if entity_id is not None else AuditEvent.EntityType.NONE
        ),
        entity_id=entity_id,
        metadata={'reason_code': 'scope_denied'},
        request=request,
    )


def _department_in_church(church, department_id, request, user):
    department = Department.objects.filter(
        pk=department_id, church=church,
    ).first()
    if department is None:
        _record_scope_denied(user, church, request, entity_id=department_id)
        raise ScopeDenied()
    require_department_scope(user, department, request=request)
    return department


def _explicit_department_id(request):
    """Departamento pedido por `scope=department:<id>` ou `department=<id>`."""
    scope = request.query_params.get('scope')
    if scope and scope not in ('church',) and not scope.startswith(
        'department:',
    ):
        raise ValidationError({
            'scope': 'Use church ou department:<id>.',
        })
    if scope and scope.startswith('department:'):
        return _parse_department_id(scope.split(':', 1)[1])
    raw_department = request.query_params.get('department')
    if raw_department:
        return _parse_department_id(raw_department)
    return None


class ChurchScopedModelViewSet(viewsets.ModelViewSet):
    """ModelViewSet que sempre filtra pela igreja ativa do usuário.

    Models com campo `church` são filtrados automaticamente. Models aninhados
    (sem `church` direto) devem sobrescrever `get_queryset` usando `get_church()`
    a partir do pai, jamais aceitando IDs de outra igreja.
    """

    permission_classes = [IsAuthenticated]

    def get_church(self):
        church = getattr(self.request.user, 'church', None)
        if church is None:
            raise ActiveChurchRequired()
        return church

    def get_queryset(self):
        queryset = super().get_queryset()
        model = queryset.model
        if any(field.name == 'church' for field in model._meta.fields):
            return queryset.filter(church=self.get_church())
        return queryset

    def perform_create(self, serializer):
        meta = getattr(serializer, 'Meta', None)
        model = getattr(meta, 'model', None)
        if model is not None and any(
            field.name == 'church' for field in model._meta.fields
        ):
            serializer.save(church=self.get_church())
        else:
            serializer.save()


class HealthView(APIView):
    """Healthcheck do módulo; sem dados sensíveis."""

    permission_classes = [AllowAny]

    def get(self, request):
        return Response({'status': 'ok', 'module': 'scheduling'})


class OverviewView(APIView):
    """Visão mensal da igreja ou de um departamento."""

    permission_classes = [IsAuthenticated]

    def get(self, request):
        church = get_active_church(request)
        month = _parse_month(request)
        department_id = _explicit_department_id(request)
        visible_department_ids = None

        if department_id is not None:
            _department_in_church(church, department_id, request, request.user)
        elif request.query_params.get('scope') == 'church':
            if not can_read_church(request.user, church):
                _record_scope_denied(request.user, church, request)
                raise ScopeDenied()
        elif not can_read_church(request.user, church):
            visible_department_ids = set(
                get_visible_departments(
                    request.user, church,
                ).values_list('id', flat=True),
            )
            if not visible_department_ids:
                _record_scope_denied(request.user, church, request)
                raise ScopeDenied()

        payload = build_overview(
            church,
            month,
            visible_department_ids=visible_department_ids,
            department_id=department_id,
        )
        return Response(OverviewSerializer(payload).data)


class ActivityViewSet(viewsets.GenericViewSet):
    """Atividades do mês: leitura, criação avulsa, edição e cancelamento."""

    permission_classes = [IsAuthenticated]
    http_method_names = ['get', 'post', 'patch', 'head', 'options']

    def get_church(self):
        return get_active_church(self.request)

    def get_queryset(self):
        queryset = Activity.objects.filter(church=self.get_church())
        if self.action == 'list':
            return get_visible_activity_queryset(
                self.request.user, self.get_church(), queryset,
            ).order_by('occurrence_date', 'start_time', 'id')
        return queryset

    def _scoped_department_ids(self):
        """IDs visíveis para quem não lê a igreja inteira; None para leitura ampla."""
        church = self.get_church()
        if can_read_church(self.request.user, church):
            return None
        return set(
            get_visible_departments(
                self.request.user, church,
            ).values_list('id', flat=True),
        )

    def _detail_payload(self, activity):
        return ActivityDetailSerializer(
            build_activity_detail(
                activity,
                department_ids=self._scoped_department_ids(),
                request=self.request,
            ),
        ).data

    @staticmethod
    def _duplicate_warning(activity):
        duplicates = Activity.objects.filter(
            church=activity.church,
            source=Activity.Source.AVULSA,
            occurrence_date=activity.occurrence_date,
            title__iexact=activity.title,
        ).exclude(pk=activity.pk)
        if activity.start_time is None:
            duplicates = duplicates.filter(start_time__isnull=True)
        else:
            duplicates = duplicates.filter(start_time=activity.start_time)
        duplicate = duplicates.order_by('id').first()
        if duplicate is None:
            return None
        return {
            'code': 'scheduling.activity_duplicate',
            'detail': (
                'Já existe uma atividade com este título, data e horário. '
                'Confira se não é a mesma programação.'
            ),
            'activity_id': duplicate.id,
        }

    def list(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        activities = list(page if page is not None else queryset)
        payload = ActivityDetailSerializer(
            load_activity_rows(
                activities,
                department_ids=self._scoped_department_ids(),
                request=self.request,
            ),
            many=True,
        ).data
        if page is not None:
            return self.get_paginated_response(payload)
        return Response(payload)

    def retrieve(self, request, pk=None):
        activity = self.get_object()
        require_activity_read(request.user, activity, request)
        return Response(self._detail_payload(activity))

    def create(self, request):
        church = self.get_church()
        serializer = ActivityWriteSerializer(
            data=request.data, context={'request': request},
        )
        serializer.is_valid(raise_exception=True)
        require_create_activity(
            request.user,
            church,
            serializer.validated_data.get('departments', []),
            request=request,
        )
        activity = serializer.save(
            church=church, source=Activity.Source.AVULSA,
        )
        audit.record_event(
            action=AuditEvent.Action.SCHEDULE_CREATED,
            actor=request.user,
            church=church,
            entity_type=AuditEvent.EntityType.ACTIVITY,
            entity_id=activity.id,
            metadata={'source': 'app'},
            request=request,
        )
        payload = dict(self._detail_payload(activity))
        payload['duplicate_warning'] = self._duplicate_warning(activity)
        return Response(payload, status=status.HTTP_201_CREATED)

    def partial_update(self, request, pk=None):
        activity = self.get_object()
        require_activity_manage(request.user, activity, request)
        serializer = ActivityWriteSerializer(
            activity,
            data=request.data,
            partial=True,
            context={'request': request},
        )
        serializer.is_valid(raise_exception=True)
        activity = serializer.save()
        self._bump_published_version(activity, request.user)
        audit.record_event(
            action=AuditEvent.Action.SCHEDULE_UPDATED,
            actor=request.user,
            church=activity.church,
            entity_type=AuditEvent.EntityType.ACTIVITY,
            entity_id=activity.id,
            metadata={'source': 'app'},
            request=request,
        )
        return Response(self._detail_payload(activity))

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        activity = self.get_object()
        require_activity_manage(request.user, activity, request)
        if activity.status != Activity.Status.CANCELLED:
            activity.status = Activity.Status.CANCELLED
            activity.save(update_fields=['status', 'updated_at'])
            self._bump_published_version(activity, request.user)
            audit.record_event(
                action=AuditEvent.Action.SCHEDULE_UPDATED,
                actor=request.user,
                church=activity.church,
                entity_type=AuditEvent.EntityType.ACTIVITY,
                entity_id=activity.id,
                metadata={'source': 'app', 'reason_code': 'cancelled'},
                request=request,
            )
        return Response(self._detail_payload(activity))

    @staticmethod
    def _bump_published_version(activity, actor):
        scale = Scale.objects.filter(
            activity=activity, status=Scale.Status.PUBLISHED,
        ).first()
        if scale is None:
            return
        scale.version += 1
        scale.updated_by = actor
        scale.save(update_fields=['version', 'updated_by', 'updated_at'])


class _ExportBaseView(APIView):
    permission_classes = [IsAuthenticated]

    def get_export(self, request):
        church = get_active_church(request)
        month = _parse_month(request)
        department_id = _explicit_department_id(request)
        department = None
        if department_id is not None:
            department = _department_in_church(
                church, department_id, request, request.user,
            )
        elif request.query_params.get('scope') == 'church':
            if not can_read_church(request.user, church):
                _record_scope_denied(request.user, church, request)
                raise ScopeDenied()
        elif not can_read_church(request.user, church):
            # A liderança exporta no escopo do departamento, nunca a igreja
            # inteira (matriz de permissões do contrato).
            _record_scope_denied(request.user, church, request)
            raise ScopeDenied()

        scope_type = (
            ExportSnapshot.ScopeType.DEPARTMENT
            if department is not None
            else ExportSnapshot.ScopeType.CHURCH
        )
        data = build_export(
            church,
            month,
            scope_type=scope_type,
            department=department,
            request=request,
        )
        return church, month, department, scope_type, data


class ExportPreviewView(_ExportBaseView):
    def get(self, request):
        _, _, _, _, data = self.get_export(request)
        return Response(
            ExportPreviewSerializer(build_preview_payload(data)).data,
        )


class ExportPdfView(_ExportBaseView):
    PDF_FORMATS = {'cards', 'matrix'}

    def get(self, request):
        pdf_format = request.query_params.get('pdf_format', 'cards')
        if pdf_format not in self.PDF_FORMATS:
            return Response(
                {'detail': 'Formato de PDF inválido.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        church, month, department, scope_type, data = self.get_export(request)
        pdf_bytes = build_pdf(data, pdf_format)
        record_export(
            church=church,
            month_start=month,
            scope_type=scope_type,
            department=department,
            version=data['version'],
            actor=request.user,
            request=request,
            source='pdf',
        )
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = (
            f'attachment; filename="escala-{data["month"]}-{pdf_format}.pdf"'
        )
        return response


class ExportTextView(_ExportBaseView):
    def get(self, request):
        church, month, department, scope_type, data = self.get_export(request)
        text = build_text(data)
        record_export(
            church=church,
            month_start=month,
            scope_type=scope_type,
            department=department,
            version=data['version'],
            actor=request.user,
            request=request,
            source='text',
        )
        return Response({
            'text': text,
            'version': data['version'],
            'updated_at': data['updated_at'],
            'official_url': data['official_url'],
        })
