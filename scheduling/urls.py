"""Rotas do módulo de escalas."""
from django.urls import path
from rest_framework.routers import DefaultRouter

from .viewsets import (
    ActivityViewSet,
    ExportPdfView,
    ExportPreviewView,
    ExportTextView,
    HealthView,
    OverviewView,
)

app_name = 'scheduling'

router = DefaultRouter()
router.register('activities', ActivityViewSet, basename='activity')

urlpatterns = [
    path('health/', HealthView.as_view(), name='health'),
    path('overview/', OverviewView.as_view(), name='overview'),
    path(
        'exports/monthly/preview/',
        ExportPreviewView.as_view(),
        name='export-preview',
    ),
    path(
        'exports/monthly/pdf/',
        ExportPdfView.as_view(),
        name='export-pdf',
    ),
    path(
        'exports/monthly/text/',
        ExportTextView.as_view(),
        name='export-text',
    ),
] + router.urls
