"""Viewsets e views do módulo de escalas."""
from rest_framework import viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from scheduling.exceptions import ActiveChurchRequired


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
