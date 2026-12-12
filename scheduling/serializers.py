"""Serializers do módulo de escalas.

O serializer-base garante que nada seja lido ou gravado fora da igreja ativa.
Serializers concretos das histórias herdam dele e declaram apenas os campos.
Os serializers de saída abaixo documentam o contrato da US1 e transformam os
dicionários calculados pelos serviços; eles não expõem telefone, e-mail, CPF
nem motivo de ausência.
"""
from rest_framework import serializers

from scheduling.exceptions import ActiveChurchRequired
from scheduling.models import Activity, ActivityDepartment, Department


def get_active_church(request):
    """Igreja ativa do usuário autenticado; erro de negócio se não houver."""
    user = getattr(request, 'user', None)
    church = getattr(user, 'church', None)
    if church is None:
        raise ActiveChurchRequired()
    return church


class ChurchScopedModelSerializer(serializers.ModelSerializer):
    """ModelSerializer que valida e injeta a igreja ativa.

    - `church` nunca é obrigatório no payload: o servidor usa a igreja ativa.
    - Tentar gravar em outra igreja é recusado com 400.
    - A injeção ocorre em `to_internal_value` porque os validators de
      unicidade (ex.: `UniqueConstraint(church, name)`) rodam antes de
      `validate` e precisam enxergar a igreja.
    """

    def get_fields(self):
        fields = super().get_fields()
        if 'church' in fields:
            fields['church'].required = False
        return fields

    def to_internal_value(self, data):
        attrs = super().to_internal_value(data)
        request = self.context.get('request')
        if request is None:
            return attrs

        church = get_active_church(request)
        model = getattr(self.Meta, 'model', None)
        if model is None or not any(
            field.name == 'church' for field in model._meta.fields
        ):
            return attrs

        if 'church' in attrs and attrs['church'] != church:
            raise serializers.ValidationError({
                'church': 'A igreja informada não é a igreja ativa.',
            })
        attrs['church'] = church
        return attrs


# --------------------------------------------------------------------------- #
# Saída da visão mensal (US1)
# --------------------------------------------------------------------------- #
class CoverageSummarySerializer(serializers.Serializer):
    required = serializers.IntegerField(min_value=0)
    filled = serializers.IntegerField(min_value=0)
    confirmed = serializers.IntegerField(min_value=0)
    pending_confirmation = serializers.IntegerField(min_value=0)


class OverviewPositionPersonSerializer(serializers.Serializer):
    name = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    display_state = serializers.CharField(allow_blank=True)
    display_state_label = serializers.CharField(allow_blank=True)


class OverviewPositionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    function = serializers.CharField()
    team = serializers.CharField(allow_blank=True)
    required = serializers.IntegerField(min_value=0)
    filled = serializers.IntegerField(min_value=0)
    state = serializers.CharField()
    state_label = serializers.CharField()
    people = OverviewPositionPersonSerializer(many=True)


class DepartmentCoverageSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    required = serializers.IntegerField(min_value=0)
    filled = serializers.IntegerField(min_value=0)
    confirmed = serializers.IntegerField(min_value=0)
    pending_confirmation = serializers.IntegerField(min_value=0, required=False)
    status = serializers.CharField()
    attention_details = serializers.ListField(
        child=serializers.CharField(), required=False,
    )
    positions = OverviewPositionSerializer(many=True, required=False)


class OverviewServiceRoleSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    person = serializers.CharField(allow_blank=True)
    target_type = serializers.CharField()
    department_name = serializers.CharField(allow_blank=True)
    assigned_member_name = serializers.CharField(allow_blank=True)


class OverviewActivitySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    date = serializers.CharField()
    start_time = serializers.CharField(allow_null=True)
    end_time = serializers.CharField(allow_null=True)
    title = serializers.CharField()
    category = serializers.CharField(allow_blank=True)
    requires_scale = serializers.BooleanField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    coverage = CoverageSummarySerializer()
    departments = DepartmentCoverageSerializer(many=True)
    service_roles = OverviewServiceRoleSerializer(many=True, required=False)
    attention = serializers.ListField(child=serializers.CharField())
    updated_at = serializers.CharField(allow_null=True)
    source = serializers.CharField(required=False)
    lifecycle = serializers.CharField(required=False)
    location = serializers.CharField(required=False, allow_blank=True)
    description = serializers.CharField(required=False, allow_blank=True)


class OverviewSummarySerializer(serializers.Serializer):
    activities = serializers.IntegerField(min_value=0)
    attention = serializers.IntegerField(min_value=0)
    ready = serializers.IntegerField(min_value=0)


class SchedulingScopeSerializer(serializers.Serializer):
    type = serializers.ChoiceField(choices=['church', 'department'])
    department = serializers.IntegerField(allow_null=True)
    department_name = serializers.CharField(
        allow_null=True, required=False,
    )


class OverviewSerializer(serializers.Serializer):
    month = serializers.CharField()
    scope = SchedulingScopeSerializer()
    version = serializers.IntegerField(min_value=0)
    updated_at = serializers.CharField(allow_null=True)
    summary = OverviewSummarySerializer()
    activities = OverviewActivitySerializer(many=True)


# --------------------------------------------------------------------------- #
# Detalhe da atividade
# --------------------------------------------------------------------------- #
class ParticipationPersonSerializer(serializers.Serializer):
    participation = serializers.IntegerField()
    name = serializers.CharField()
    photo_url = serializers.CharField(allow_null=True, required=False)
    status = serializers.CharField()
    status_label = serializers.CharField()
    source = serializers.CharField()


class ActivityPositionDetailSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    function = serializers.CharField()
    team = serializers.CharField(allow_blank=True)
    required = serializers.IntegerField(min_value=0)
    filled = serializers.IntegerField(min_value=0)
    confirmed = serializers.IntegerField(min_value=0)
    state = serializers.CharField()
    state_label = serializers.CharField()
    people = ParticipationPersonSerializer(many=True)


class ActivityDepartmentDetailSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    required = serializers.IntegerField(min_value=0)
    filled = serializers.IntegerField(min_value=0)
    confirmed = serializers.IntegerField(min_value=0)
    pending_confirmation = serializers.IntegerField(min_value=0)
    status = serializers.CharField()
    status_label = serializers.CharField()
    attention = serializers.ListField(child=serializers.CharField())
    attention_details = serializers.ListField(
        child=serializers.CharField(), required=False,
    )
    positions = ActivityPositionDetailSerializer(many=True)


class ActivityServiceRoleSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    person = serializers.CharField(allow_blank=True)
    target_type = serializers.CharField(allow_blank=True)
    department_name = serializers.CharField(allow_blank=True)
    assigned_member_name = serializers.CharField(allow_blank=True)


class ActivityScaleInfoSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    version = serializers.IntegerField(min_value=0)
    published_at = serializers.CharField(allow_null=True)
    updated_at = serializers.CharField(allow_null=True)


class ActivityDetailSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    date = serializers.CharField()
    start_time = serializers.CharField(allow_null=True)
    end_time = serializers.CharField(allow_null=True)
    title = serializers.CharField()
    category = serializers.CharField(allow_blank=True)
    location = serializers.CharField(allow_blank=True)
    description = serializers.CharField(allow_blank=True)
    requires_scale = serializers.BooleanField()
    source = serializers.CharField()
    lifecycle = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    coverage = CoverageSummarySerializer()
    departments = ActivityDepartmentDetailSerializer(many=True)
    service_roles = ActivityServiceRoleSerializer(many=True)
    scale = ActivityScaleInfoSerializer(allow_null=True)
    attention = serializers.ListField(child=serializers.CharField())
    updated_at = serializers.CharField(allow_null=True)


# --------------------------------------------------------------------------- #
# Exportação mensal
# --------------------------------------------------------------------------- #
class ExportPositionPersonSerializer(serializers.Serializer):
    name = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    display_state = serializers.CharField(allow_blank=True)
    display_state_label = serializers.CharField(allow_blank=True)


class ExportPositionSerializer(serializers.Serializer):
    function = serializers.CharField()
    team = serializers.CharField(allow_blank=True)
    state = serializers.CharField()
    state_label = serializers.CharField()
    line = serializers.CharField()
    people = ExportPositionPersonSerializer(many=True)


class ExportDepartmentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    positions = ExportPositionSerializer(many=True)


class ExportServiceRoleSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    person = serializers.CharField(allow_blank=True)
    target_type = serializers.CharField(allow_blank=True)
    department_name = serializers.CharField(allow_blank=True)
    assigned_member_name = serializers.CharField(allow_blank=True)


class ExportActivitySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    date = serializers.CharField()
    date_label = serializers.CharField()
    time_label = serializers.CharField()
    title = serializers.CharField()
    category = serializers.CharField(allow_blank=True)
    requires_scale = serializers.BooleanField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    departments = ExportDepartmentSerializer(many=True)
    service_roles = ExportServiceRoleSerializer(many=True)


class PdfColumnSerializer(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()
    visible = serializers.BooleanField()
    order = serializers.IntegerField()


class ExportPreviewSerializer(serializers.Serializer):
    month = serializers.CharField()
    scope = SchedulingScopeSerializer()
    version = serializers.IntegerField(min_value=0)
    updated_at = serializers.CharField(allow_null=True)
    columns = PdfColumnSerializer(many=True)
    logo_url = serializers.CharField(allow_null=True, required=False)
    church_name = serializers.CharField()
    verse = serializers.CharField(allow_blank=True)
    verse_reference = serializers.CharField(allow_blank=True)
    verse_translation = serializers.CharField(allow_blank=True)
    footer_message = serializers.CharField(allow_blank=True)
    contact_text = serializers.CharField(allow_blank=True)
    official_url = serializers.CharField()
    qr_url = serializers.CharField()
    activities = ExportActivitySerializer(many=True)


# --------------------------------------------------------------------------- #
# Escrita de atividade avulsa
# --------------------------------------------------------------------------- #
class ActivityWriteSerializer(serializers.ModelSerializer):
    """Cria/edita atividades. A igreja e a origem são definidas pelo servidor."""

    date = serializers.DateField(source='occurrence_date')
    departments = serializers.PrimaryKeyRelatedField(
        queryset=Department.objects.all(),
        many=True,
        required=False,
        write_only=True,
    )

    class Meta:
        model = Activity
        fields = [
            'id', 'date', 'start_time', 'end_time', 'title', 'category',
            'location', 'description', 'requires_scale', 'departments',
        ]
        read_only_fields = ['id']

    def validate_departments(self, departments):
        request = self.context.get('request')
        if request is None:
            return departments
        church = get_active_church(request)
        for department in departments:
            if department.church_id != church.id:
                raise serializers.ValidationError(
                    'O departamento não pertence à igreja ativa.',
                )
        return departments

    def validate(self, attrs):
        instance = self.instance
        request = self.context.get('request')
        if (
            instance is not None
            and instance.source == Activity.Source.CALENDAR
        ):
            allowed = {'requires_scale', 'location', 'description'}
            requested = set(getattr(self, 'initial_data', {}).keys())
            blocked = requested - allowed
            if blocked:
                raise serializers.ValidationError({
                    'detail': (
                        'Atividade do calendário: edite título, data e horário '
                        'no calendário da igreja. Aqui você pode ajustar apenas '
                        'escala, local e observações.'
                    ),
                })
        if instance is not None and 'departments' in attrs:
            raise serializers.ValidationError({
                'departments': (
                    'Os departamentos exigidos são definidos na montagem da '
                    'escala e não podem ser alterados por este endpoint.'
                ),
            })

        start_time = attrs.get('start_time', getattr(instance, 'start_time', None))
        end_time = attrs.get('end_time', getattr(instance, 'end_time', None))
        if start_time and end_time and end_time <= start_time:
            raise serializers.ValidationError({
                'end_time': 'O horário de fim deve ser após o início.',
            })
        if request is None:
            return attrs
        get_active_church(request)
        return attrs

    def create(self, validated_data):
        departments = validated_data.pop('departments', [])
        activity = super().create(validated_data)
        for department in departments:
            ActivityDepartment.objects.get_or_create(
                activity=activity, department=department,
            )
        return activity
