# Contrato del bloqueo de una tarjeta en la cola

Cómo una tarjeta bloqueada o fallida le dice a Factory **por qué** se bloqueó, para que el back y el front
muestren un motivo estable y traducible en lugar de texto libre. Todo lo nuevo es opcional: sin él, el
comportamiento es el de siempre.

## 1. Objeto `block` del reporte de estado

Cada elemento de `cards[]` del reporte de estado de la cola puede traer:

```json
{ "status": "blocked", "note": "...", "block": { "code": "size_gate", "detail": "texto breve" } }
```

- `block` es **opcional**; `schema` del reporte sigue en `1`. Un reporte sin `block` es válido.
- `code`: cadena del catálogo cerrado (sección 2). `detail`: texto libre de apoyo, opcional.
- Solo tiene sentido en tarjetas con `status` `blocked` o `failed`; las demás no lo llevan.

## 2. Catálogo cerrado de códigos

| Código | Motivo |
|---|---|
| `size_gate` | El plan supera el umbral de tareas o de repos permitido. |
| `missing_info` | Falta información para ejecutar (tag Incompleto). |
| `depends_on_branch` | Depende de una rama que aún no está publicada. |
| `quota` | Se agotó la cuota de Claude. |
| `test_loop` | Bucle de pruebas: las pruebas fallan y se repite sin salida. |
| `stalled` | Sin avance: la sesión quedó atascada. |
| `excluded_from_deploy` | Chocó con la rama de integración tras adaptarla y quedó fuera del despliegue. |
| `tenants_failed` | Falló la preparación o migración de tenants. |
| `qa_blocked` | QA no pudo continuar. |
| `ia_fallo` | Falló la ejecución de la IA. |
| `fix_rejected` | La corrección fue rechazada. |
| `run_down` | La corrida o el entorno de ejecución cayó. |
| `unknown` | Motivo no determinado (valor por omisión). |

## 3. Línea final de la sesión

El ejecutor cierra la sesión con una línea de resultado. Para bloquear:

```
RESULTADO: BLOQUEADA [codigo] — motivo
```

- El código va entre corchetes y es **opcional**. Sin él, el motivo queda como `unknown` o el agente lo deduce
  del texto (sección 5).
- El texto tras el guion largo es el motivo legible y alimenta `detail`.
- Las líneas sin corchetes siguen siendo válidas y se interpretan como antes.

## 4. Reglas

- Un código fuera del catálogo se guarda como `unknown`.
- `detail` tiene como máximo 300 caracteres; lo que exceda se recorta.
- **El ejecutor manda**: si informa un `code` no vacío, se respeta tal cual. El agente solo deduce cuando falta.
- Una tarjeta que termina bien (`done`) nunca recibe `block`.
- El código es estable (clave de traducción en el back); el texto libre no se usa para decidir lógica.

## 5. Frases que el agente reconoce

Si el ejecutor no manda código, el agente lo deduce del `note` o `result` (sin distinguir mayúsculas ni
acentos). Basta con que el texto contenga:

| Texto reconocido | Código |
|---|---|
| `size_gate`, «supera el size», «umbral» | `size_gate` |
| «falta información», «incompleto» | `missing_info` |
| «depende de» o «rama» junto con «publicad…» o «fusionad…» | `depends_on_branch` |
| «cuota», «hit your», «limit» junto con «resets» | `quota` |
| «bucle de pruebas» | `test_loop` |
| «atasco», «sin avance» | `stalled` |
| cualquier otro texto | `unknown` |

Los códigos `excluded_from_deploy`, `tenants_failed`, `qa_blocked`, `ia_fallo`, `fix_rejected` y `run_down` no
se deducen: el ejecutor debe enviarlos explícitamente.
