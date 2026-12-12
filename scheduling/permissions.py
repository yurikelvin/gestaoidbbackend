"""Permissões e escopos do módulo de escalas.

Regra central: o papel da igreja lê a visão ampla; editar/publicar exige um
escopo ativo de departamento ou de setor. ADMIN (staff/superuser) passa.
Nenhuma consulta cruza igrejas: o escopo é sempre resolvido na igreja ativa.
"""
from django.db.models import Q

from accounts.models import AuditEvent, ChurchMembership
from accounts.permissions import is_admin

from scheduling.exceptions import ScopeDenied
from scheduling.models import (
    Activity,
    Department,
    DepartmentRole,
    SchedulingSettings,
    SectorRole,
)
from scheduling.services import audit
from scheduling.services.audit import record_scope_denied

CHURCH_READ_ROLES = frozenset({
    ChurchMembership.Role.PASTOR,
    ChurchMembership.Role.ADMIN_TECNICO,
    ChurchMembership.Role.SECRETARIA,
})

# Manter a programação da igreja (criar/editar/cancelar atividade) é papel da
# secretaria/pastorado e do Admin Técnico, além do ADMIN. Liderança de
# departamento só opera atividades dos seus próprios departamentos.
CHURCH_ACTIVITY_MANAGER_ROLES = frozenset({
    ChurchMembership.Role.PASTOR,
    ChurchMembership.Role.ADMIN_TECNICO,
    ChurchMembership.Role.SECRETARIA,
})


def _active_church(user, church=None):
    if church is not None:
        return church
    return getattr(user, 'church', None)


def _scope_filter(user, church):
    """Filtro de departamentos por escopo direto ou por setor, na igreja ativa."""
    direct = DepartmentRole.objects.filter(
        user=user, is_active=True, department__church=church,
    ).values_list('department_id', flat=True)
    sector_ids = SectorRole.objects.filter(
        user=user, is_active=True, sector__church=church,
    ).values_list('sector_id', flat=True)
    by_sector = Department.objects.filter(
        church=church, sector_id__in=sector_ids,
    ).values_list('id', flat=True)
    return Q(id__in=direct) | Q(id__in=by_sector)


def get_visible_departments(user, church=None):
    """Departamentos que o usuário pode ler na igreja ativa."""
    church = _active_church(user, church)
    if church is None or user is None or not user.is_authenticated:
        return Department.objects.none()

    departments = Department.objects.filter(church=church)
    if is_admin(user):
        return departments
    if user.get_role_for(church) in CHURCH_READ_ROLES:
        return departments
    return departments.filter(_scope_filter(user, church)).distinct()


def get_manageable_departments(user, church=None):
    """Departamentos que o usuário pode editar/publicar na igreja ativa.

    Papéis da igreja (Pastor, Admin Técnico, Secretaria) **não** editam sem um
    escopo de departamento ou setor.
    """
    church = _active_church(user, church)
    if church is None or user is None or not user.is_authenticated:
        return Department.objects.none()

    departments = Department.objects.filter(church=church)
    if is_admin(user):
        return departments
    return departments.filter(_scope_filter(user, church)).distinct()


def require_department_scope(user, department, *, manage=False, request=None):
    """Valida o acesso ao departamento; audita e levanta 403 fora do escopo."""
    active_church = _active_church(user)
    allowed = (
        user is not None
        and department is not None
        and active_church is not None
        and department.church_id == active_church.id
    )
    if allowed:
        queryset = (
            get_manageable_departments(user, active_church)
            if manage
            else get_visible_departments(user, active_church)
        )
        allowed = queryset.filter(pk=department.pk).exists()

    if not allowed:
        if department is not None:
            record_scope_denied(
                actor=user, department=department, request=request,
            )
        raise ScopeDenied()
    return True


def can_manage_schedule(user, department):
    """Se o usuário pode montar/publicar a escala daquele departamento."""
    if user is None or department is None:
        return False
    active_church = _active_church(user)
    if active_church is None or department.church_id != active_church.id:
        return False
    return get_manageable_departments(user, active_church).filter(
        pk=department.pk,
    ).exists()


def can_view_reason(user, absence_notice):
    """Quem pode ler o motivo de uma ausência (matriz de permissões)."""
    if (
        user is None
        or absence_notice is None
        or not getattr(user, 'is_authenticated', False)
    ):
        return False

    department = absence_notice.participation.scale_section.department
    church = department.church
    if is_admin(user):
        return True

    role = user.get_role_for(church)
    if role == ChurchMembership.Role.PASTOR:
        return True
    if role == ChurchMembership.Role.ADMIN_TECNICO:
        return SchedulingSettings.for_church(
            church,
        ).allow_admin_technician_reason_access

    return get_manageable_departments(user, church).filter(
        pk=department.pk,
    ).exists()


def can_read_church(user, church=None):
    """Leitura da visão ampla da igreja (lista e export da igreja inteira)."""
    church = _active_church(user, church)
    if church is None or user is None or not user.is_authenticated:
        return False
    if is_admin(user):
        return True
    return user.get_role_for(church) in CHURCH_READ_ROLES


def can_manage_church_activities(user, church=None):
    """Quem pode criar/editar/cancelar a programação da igreja."""
    church = _active_church(user, church)
    if church is None or user is None or not user.is_authenticated:
        return False
    if is_admin(user):
        return True
    return user.get_role_for(church) in CHURCH_ACTIVITY_MANAGER_ROLES


def get_visible_activity_queryset(user, church, queryset=None):
    """Atividades legíveis: igreja inteira para papéis de leitura; escopo
    departamental para a liderança; programação sem escala sem vínculo é da
    igreja e continua visível para quem lê o calendário."""
    queryset = queryset if queryset is not None else Activity.objects.all()
    queryset = queryset.filter(church=church)
    if can_read_church(user, church):
        return queryset
    departments = get_visible_departments(user, church)
    if not departments.exists():
        # Sem papel de igreja e sem escopo departamental não há leitura da
        # programação, nem mesmo das atividades sem escala.
        return queryset.none()
    return queryset.filter(
        Q(departments__department__in=departments)
        | Q(positions__department__in=departments)
        | Q(
            departments__isnull=True,
            positions__isnull=True,
            requires_scale=False,
        )
    ).distinct()


def _record_activity_denied(user, activity, request=None):
    audit.record_event(
        action=AuditEvent.Action.SCHEDULE_ACCESS_DENIED,
        result=AuditEvent.Result.DENIED,
        actor=user,
        church=activity.church if activity is not None else None,
        entity_type=AuditEvent.EntityType.ACTIVITY,
        entity_id=getattr(activity, 'pk', None),
        metadata={'reason_code': 'scope_denied'},
        request=request,
    )


def require_activity_read(user, activity, request=None):
    """Leitura de uma atividade específica; 403 auditado fora do escopo."""
    if activity is None:
        raise ScopeDenied()
    active_church = _active_church(user)
    allowed = (
        active_church is not None
        and activity.church_id == active_church.id
        and get_visible_activity_queryset(
            user, active_church, Activity.objects.filter(pk=activity.pk),
        ).exists()
    )
    if not allowed:
        _record_activity_denied(user, activity, request)
        raise ScopeDenied()
    return True


def require_activity_manage(user, activity, request=None):
    """Edição/cancelamento de uma atividade; exige papel da igreja ou escopo."""
    if activity is None:
        raise ScopeDenied()
    active_church = _active_church(user)
    allowed = (
        active_church is not None
        and activity.church_id == active_church.id
        and can_manage_church_activities(user, active_church)
    )
    if not allowed and active_church is not None:
        manageable = get_manageable_departments(user, active_church)
        allowed = (
            activity.departments.filter(
                department__in=manageable,
            ).exists()
            or activity.positions.filter(
                department__in=manageable,
            ).exists()
        )
    if not allowed:
        _record_activity_denied(user, activity, request)
        raise ScopeDenied()
    return True


def require_create_activity(user, church, departments=(), request=None):
    """Permissão de criação; liderança só cria dentro do próprio escopo."""
    if can_manage_church_activities(user, church):
        return True
    departments = list(departments or [])
    manageable = get_manageable_departments(user, church)
    allowed = bool(departments) and all(
        department.church_id == church.id
        and manageable.filter(pk=department.pk).exists()
        for department in departments
    )
    if not allowed:
        audit.record_event(
            action=AuditEvent.Action.SCHEDULE_ACCESS_DENIED,
            result=AuditEvent.Result.DENIED,
            actor=user,
            church=church,
            entity_type=AuditEvent.EntityType.ACTIVITY,
            metadata={'reason_code': 'scope_denied'},
            request=request,
        )
        raise ScopeDenied()
    return True
