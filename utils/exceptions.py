"""Excepciones de dominio para orquestación transaccional centralizada."""


class DomainError(Exception):
    """Error de reglas de negocio; el mensaje se envía al usuario por WhatsApp."""

    pass
