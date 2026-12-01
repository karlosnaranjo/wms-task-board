# Relanzado de una tarjeta de la cola

Estado actual del contrato entre el back (que lanza el relanzado) y el ejecutor de la cola
(`run_queue.py` en este repo, o el equivalente de otro proyecto).

## 1. Parámetros del relanzado

El back recibe `{ card, stages?, sizeGate?, hint?, accountId? }`; solo `card` es obligatorio. El agente de
trabajo los traduce al ejecutor así:

| Parámetro | Cómo lo recibe el ejecutor |
|---|---|
| `card` | `--only <card>` (lista de tarjetas a ejecutar; el resto de la cola no se toca) |
| `stages` | `--stages a,b` (etapas a ejecutar, separadas por coma) |
| `sizeGate` | variable de entorno `QUEUE_SIZE_GATE` (umbral de tamaño por ejecución) |
| `hint` | variable de entorno `QUEUE_HINT` (pista adicional para el agente de la tarjeta) |
| `accountId` | no llega al ejecutor: el agente deja solo esa cuenta en el archivo pasado a `--accounts` |

Las variables viajan en el entorno del proceso hijo (lista de argumentos, sin shell); nunca se escriben a
disco. La pista se trata como texto no confiable.

## 2. Capacidades declaradas por el proyecto

Cada proyecto declara en `runnerFeatures` lo que su ejecutor soporta: `only`, `stages`, `size-gate`, `hint`.
El agente solo pasa los parámetros declarados; lo no declarado lo ignora y escribe un aviso en el registro
del trabajo (el relanzado sigue con lo que sí está soportado). Sin `runnerFeatures`, se asume solo `only`.

## 3. Soporte por parámetro

| Parámetro | Ejecutor de este repo | Qué debe agregar el ejecutor de otro proyecto (p. ej. Enpiso) |
|---|---|---|
| `only` | Sí: `--only` (`nargs="*"`) | Aceptar `--only <tarjeta>` y limitar la corrida a esa tarjeta |
| `stages` | No: no existe `--stages` | Opción `--stages a,b` que restrinja la corrida a esas etapas |
| `size-gate` | No: el umbral sale solo de `sprint_budget.size_gate.max_repos_touched` en la configuración | Leer `QUEUE_SIZE_GATE` y usarlo en lugar del valor de configuración |
| `hint` | No por parámetro: solo existe una pista interna (`s["hint"]`) tras cortes por bucle | Leer `QUEUE_HINT` y anexarla al prompt de la tarjeta |
| cuenta | Sí: `--accounts` con la lista de cuentas | Aceptar un archivo de cuentas; el agente lo deja con una sola cuenta activa |

Hasta que el ejecutor de este repo los soporte, `stages`, `size-gate` y `hint` no deben declararse en su
`runnerFeatures`.

## 4. Tope del umbral

El tope lo impone el back (`project.max_size_gate`): rechaza o acota `sizeGate` antes de lanzar. El ejecutor
solo recibe el valor ya acotado y no vuelve a validarlo.
