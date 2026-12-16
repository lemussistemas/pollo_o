from django.core.exceptions import ValidationError
from django.db import models

NO_DELETE_TRANSACTIONAL_MSG = (
    "No se permite eliminar registros transaccionales; utilice anulación o reversión."
)


class TransactionalQuerySet(models.QuerySet):
    """QuerySet que bloquea eliminaciones físicas masivas en entidades transaccionales."""

    def delete(self):
        raise ValidationError(NO_DELETE_TRANSACTIONAL_MSG)


class TransactionalManager(models.Manager.from_queryset(TransactionalQuerySet)):
    """Manager por defecto para modelos transaccionales protegidos contra borrado físico."""


class TransactionalModelMixin(models.Model):
    """Mixin abstracto que impide eliminar registros transaccionales vía instancia o QuerySet."""

    objects = TransactionalManager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise ValidationError(NO_DELETE_TRANSACTIONAL_MSG)
