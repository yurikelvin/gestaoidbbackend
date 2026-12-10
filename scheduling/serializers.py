"""Serializers do módulo de escalas.

O serializer-base garante que nada seja lido ou gravado fora da igreja ativa.
Serializers concretos das histórias herdam dele e declaram apenas os campos.
"""
from rest_framework import serializers

from scheduling.exceptions import ActiveChurchRequired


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
