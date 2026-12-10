"""Cria dados 100% anonimizados para validar a fundação de escalas.

Cenários do quickstart: cultos e evento vindos do calendário, atividade sem
escala e o departamento piloto Mídia com equipes, funções e participações.
Nenhum nome, telefone, e-mail ou documento real de fiel é usado.

Uso:
    python manage.py seed_scheduling_demo
    python manage.py seed_scheduling_demo --church-id 1 --month 2026-12
"""
from datetime import date, time

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from accounts.models import Church, Member
from finance.models import CalendarEvent
from scheduling.models import (
    Activity,
    ActivityPosition,
    Collaborator,
    CollaboratorFunction,
    Department,
    DepartmentFunction,
    Participation,
    Scale,
    ScaleSection,
    SchedulingSettings,
    Sector,
    Team,
)

DEMO_CHURCH_NAME = 'Igreja Demonstração Fictícia'
DEMO_DEPARTMENT_NAME = 'Mídia'
DEMO_MEMBER_NAMES = (
    'Pessoa Fictícia 1',
    'Pessoa Fictícia 2',
    'Pessoa Fictícia 3',
)


class Command(BaseCommand):
    help = (
        'Cria igreja, departamento piloto, atividades e participações '
        'totalmente fictícios para o quickstart de escalas.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--church-id',
            type=int,
            default=None,
            help='Igreja existente; sem ele, cria/reutiliza uma fictícia.',
        )
        parser.add_argument(
            '--month',
            default=None,
            help='Mês das atividades em YYYY-MM (padrão: mês atual).',
        )

    def handle(self, *args, **options):
        church = self._resolve_church(options['church_id'])
        month = self._resolve_month(options['month'])

        with transaction.atomic():
            self._seed(church, month)

        self.stdout.write(self.style.SUCCESS(
            f'Dados fictícios de escalas prontos para {church.name} '
            f'({month:%m/%Y}).',
        ))

    def _resolve_church(self, church_id):
        if church_id is not None:
            church = Church.objects.filter(pk=church_id).first()
            if church is None:
                raise CommandError('Igreja não encontrada.')
            return church

        church, _ = Church.objects.get_or_create(
            name=DEMO_CHURCH_NAME,
            defaults={
                'church_type': Church.ChurchType.INDEPENDENT,
                'status': 'ACTIVE',
                'is_approved': True,
                'city': 'Campina Grande',
                'state': 'PB',
            },
        )
        return church

    def _resolve_month(self, month):
        if not month:
            return timezone.localdate().replace(day=1)
        try:
            year_text, month_text = month.split('-', 1)
            return date(int(year_text), int(month_text), 1)
        except (TypeError, ValueError) as exc:
            raise CommandError('Use o formato YYYY-MM para --month.') from exc

    def _seed(self, church, month):
        SchedulingSettings.for_church(church)
        department = self._seed_department(church)
        members = self._seed_members(church)
        collaborators = self._seed_collaborators(department, members)
        activities = self._seed_activities(church, month)
        self._seed_scale(activities[0], department, collaborators)

    def _seed_department(self, church):
        sector, _ = Sector.objects.get_or_create(
            church=church, name='Comunicação',
        )
        department, _ = Department.objects.get_or_create(
            church=church,
            name=DEMO_DEPARTMENT_NAME,
            defaults={'sector': sector, 'color': '#228be6'},
        )
        camera, _ = Team.objects.get_or_create(
            department=department, name='Câmera',
        )
        transmission, _ = Team.objects.get_or_create(
            department=department, name='Transmissão',
        )
        photography, _ = DepartmentFunction.objects.get_or_create(
            department=department,
            name='Fotografia',
            defaults={'team': camera, 'sort_order': 1},
        )
        sound, _ = DepartmentFunction.objects.get_or_create(
            department=department,
            name='Operador de Som',
            defaults={'team': transmission, 'sort_order': 2},
        )
        DepartmentFunction.objects.get_or_create(
            department=department,
            name='Direção',
            defaults={'sort_order': 0},
        )
        self._primary_functions = (photography, sound)
        return department

    def _seed_members(self, church):
        members = []
        for index, name in enumerate(DEMO_MEMBER_NAMES, start=1):
            member = Member.objects.filter(church=church, name=name).first()
            if member is None:
                member = Member.objects.create(
                    church=church,
                    name=name,
                    phone=f'(83) 90000-000{index}',
                    email=f'pessoa{index}@exemplo.invalid',
                    status=Member.Status.ACTIVE,
                    lifecycle_stage=Member.LifecycleStage.ACTIVE,
                )
            members.append(member)
        return members

    def _seed_collaborators(self, department, members):
        collaborators = []
        for index, member in enumerate(members):
            collaborator, _ = Collaborator.objects.get_or_create(
                department=department,
                member=member,
                defaults={'source': Collaborator.Source.MEMBER},
            )
            for function in getattr(self, '_primary_functions', ())[:1]:
                CollaboratorFunction.objects.get_or_create(
                    collaborator=collaborator,
                    function=function,
                    defaults={'is_primary': index == 0},
                )
            collaborators.append(collaborator)

        manual, _ = Collaborator.objects.get_or_create(
            department=department,
            manual_name='Visitante Fictício',
            defaults={
                'source': Collaborator.Source.MANUAL,
                'manual_phone': '(83) 90000-0099',
            },
        )
        collaborators.append(manual)
        return collaborators

    def _seed_activities(self, church, month):
        calendar_specs = (
            ('Culto da Manhã', 7, time(9, 0), CalendarEvent.Category.CULTO),
            ('Culto da Noite', 14, time(18, 30), CalendarEvent.Category.CULTO),
            (
                'Conferência Fictícia',
                21,
                time(19, 0),
                CalendarEvent.Category.EVENT,
            ),
        )
        activities = []
        for title, day, start_time, category in calendar_specs:
            event, _ = CalendarEvent.objects.get_or_create(
                church=church,
                title=title,
                date=date(month.year, month.month, day),
                audience=CalendarEvent.Audience.GENERAL,
                defaults={
                    'category': category,
                    'start_time': start_time,
                    'end_time': time(start_time.hour + 2, start_time.minute),
                },
            )
            activity, _ = Activity.objects.get_or_create(
                calendar_event=event,
                occurrence_date=event.date,
                defaults={
                    'church': church,
                    'source': Activity.Source.CALENDAR,
                    'title': title,
                    'category': category,
                    'start_time': start_time,
                    'end_time': event.end_time,
                    'location': 'Templo Fictício',
                },
            )
            activities.append(activity)

        avulsa_specs = (
            ('Ensaio do Coral Fictício', 10, False),
            ('Reunião de Líderes Fictícios', 17, False),
        )
        for title, day, requires_scale in avulsa_specs:
            activity, _ = Activity.objects.get_or_create(
                church=church,
                occurrence_date=date(month.year, month.month, day),
                title=title,
                source=Activity.Source.AVULSA,
                defaults={
                    'requires_scale': requires_scale,
                    'start_time': time(19, 30),
                    'end_time': time(21, 0),
                },
            )
            activities.append(activity)
        return activities

    def _seed_scale(self, activity, department, collaborators):
        scale, _ = Scale.objects.get_or_create(activity=activity)
        section, _ = ScaleSection.objects.get_or_create(
            scale=scale, department=department,
        )
        photography = getattr(self, '_primary_functions', (None,))[0]
        if photography is None:
            return
        position, _ = ActivityPosition.objects.get_or_create(
            activity=activity,
            department=department,
            function=photography,
            defaults={'required_count': 2},
        )
        for index, collaborator in enumerate(collaborators[:2]):
            confirmed = index == 0
            Participation.objects.get_or_create(
                scale=scale,
                collaborator=collaborator,
                defaults={
                    'scale_section': section,
                    'position': position,
                    'status': (
                        Participation.Status.CONFIRMED
                        if confirmed
                        else Participation.Status.PENDING
                    ),
                    'source': Participation.Source.APP,
                    'confirmed_at': timezone.now() if confirmed else None,
                },
            )
