"""Testes do comando de dados de demonstração anonimizados (T031)."""
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from accounts.models import Church, Member

from scheduling.models import (
    Activity,
    Collaborator,
    Department,
    Participation,
    SchedulingSettings,
    Team,
)
from scheduling.tests.factories import make_scheduling_church


class SeedSchedulingDemoCommandTests(TestCase):
    def setUp(self):
        self.church = make_scheduling_church('Igreja Seed Fictícia')

    def _seed(self):
        output = StringIO()
        call_command(
            'seed_scheduling_demo',
            church_id=self.church.id,
            stdout=output,
        )
        return output.getvalue()

    def test_seed_creates_the_quickstart_scenarios(self):
        output = self._seed()

        self.assertTrue(SchedulingSettings.objects.filter(church=self.church).exists())
        self.assertTrue(
            Department.objects.filter(church=self.church, name='Mídia').exists(),
        )
        self.assertGreaterEqual(
            Team.objects.filter(department__church=self.church).count(), 2,
        )
        activities = Activity.objects.filter(church=self.church)
        self.assertGreaterEqual(activities.count(), 4)
        self.assertTrue(activities.filter(requires_scale=False).exists())
        self.assertTrue(
            activities.filter(source=Activity.Source.CALENDAR).exists(),
        )
        self.assertTrue(Participation.objects.filter(
            scale__activity__church=self.church,
        ).exists())
        self.assertNotIn('cpf', output.lower())
        self.assertNotIn('telefone', output.lower())

    def test_seed_is_idempotent(self):
        self._seed()
        counts = (
            Department.objects.filter(church=self.church).count(),
            Activity.objects.filter(church=self.church).count(),
            Team.objects.filter(department__church=self.church).count(),
            Collaborator.objects.filter(department__church=self.church).count(),
            Participation.objects.filter(scale__activity__church=self.church).count(),
        )

        self._seed()

        self.assertEqual(
            counts,
            (
                Department.objects.filter(church=self.church).count(),
                Activity.objects.filter(church=self.church).count(),
                Team.objects.filter(department__church=self.church).count(),
                Collaborator.objects.filter(department__church=self.church).count(),
                Participation.objects.filter(
                    scale__activity__church=self.church,
                ).count(),
            ),
        )

    def test_seed_uses_only_fictional_people(self):
        self._seed()

        self.assertTrue(
            Member.objects.filter(
                church=self.church, name__startswith='Pessoa Fictícia',
            ).exists(),
        )
        for collaborator in Collaborator.objects.filter(
            department__church=self.church,
        ):
            if collaborator.member_id:
                self.assertIn('Fictíc', collaborator.member.name)
            else:
                self.assertIn('Fictíc', collaborator.manual_name)

    def test_seed_creates_a_fictional_church_when_none_is_given(self):
        call_command('seed_scheduling_demo', stdout=StringIO())

        self.assertTrue(
            Church.objects.filter(
                name='Igreja Demonstração Fictícia',
            ).exists(),
        )
