"""Registro sin secretos: reemplaza por *** todo valor secreto conocido (clave del agente, tokens de cuentas)."""
import logging
import threading

MASK = "***"


class Redactor:
    """Conjunto de valores secretos conocidos. `clean(texto)` los oculta; thread-safe."""

    def __init__(self, secrets=()):
        self._lock = threading.Lock()
        self._secrets = []  # ordenados de mayor a menor longitud (el más largo se reemplaza primero)
        for secret in secrets:
            self.add(secret)

    def add(self, secret):
        """Registra un valor secreto (se ignora si no es texto o está vacío)."""
        if not isinstance(secret, str) or not secret:
            return
        with self._lock:
            if secret not in self._secrets:
                self._secrets.append(secret)
                self._secrets.sort(key=len, reverse=True)

    def clean(self, text):
        """Devuelve `text` (convertido a str) con cada secreto registrado reemplazado por ***."""
        if text is None:
            return ""
        text = text if isinstance(text, str) else str(text)
        with self._lock:
            secrets = list(self._secrets)
        for secret in secrets:
            text = text.replace(secret, MASK)
        return text


class RedactingFilter(logging.Filter):
    """Filtro de `logging` que limpia el mensaje ya formateado y la traza de excepción."""

    def __init__(self, redactor):
        super().__init__()
        self.redactor = redactor

    def filter(self, record):
        record.msg = self.redactor.clean(record.getMessage())
        record.args = None
        if record.exc_info:
            text = logging.Formatter().formatException(record.exc_info)
            record.exc_text = self.redactor.clean(text)
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = self.redactor.clean(record.exc_text)
        return True


def install_redaction(handler_or_logger, redactor):
    """Instala `RedactingFilter` en un handler (recomendado) o logger y lo devuelve."""
    flt = RedactingFilter(redactor)
    handler_or_logger.addFilter(flt)
    return flt
