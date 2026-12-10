"""Rotas do módulo de escalas."""
from django.urls import path
from rest_framework.routers import DefaultRouter

from .viewsets import HealthView

app_name = 'scheduling'

router = DefaultRouter()

urlpatterns = [
    path('health/', HealthView.as_view(), name='health'),
] + router.urls
