# Fixtures de la línea base

Copias de referencia de la configuración de los tres proyectos que usa el orquestador. Las pruebas de contrato
las leen para fijar el comportamiento actual; nunca contienen secretos.

| Archivo | Qué es |
|---|---|
| `factory.json` | Copia real de `config.local.json` del task-board, con `admin_api.token` y los datos del desarrollador redactados (`<redacted>`). El resto de claves va tal cual. No incluye `deploy_pruebas` (en el original está sin configurar a propósito, como `_deploy_pruebas`). |
| `enpiso.json` | **Modelo sintético** (`"_synthetic": true`) construido desde `config.example.json`: repos back/front, ids de columnas y tags propios. |
| `once.json` | **Modelo sintético** (`"_synthetic": true`), igual que el anterior, con ids distintos a Factory y Enpiso para detectar mezclas. |

Enpiso y ONCE son modelos: no hubo acceso a sus carpetas. Pendiente manual: reemplazarlos por copias reales.

## Cómo reemplazarlos por copias reales

1. Copiar el `config.local.json` del proyecto sobre `enpiso.json` / `once.json`.
2. Redactar `admin_api.token` (`"<redacted>"`) y el nombre/correo del desarrollador, y quitar `_synthetic`.
3. Verificar con `grep -c "<valor del token>" tasks/_scripts/tests/fixtures/baseline/*` que da 0 en todos.
4. Ajustar las pruebas de contrato si los ids reales difieren de los del modelo.
