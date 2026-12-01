---
name: deploy-production
description: Despliega a producción los repos ya liberados, con confirmación explícita, comprobaciones y reversa automática. Solo después de release-version y solo si el perfil declara environments.production.
---

# deploy-production

Paso **propio y opcional** posterior a la liberación. Nunca se ejecuta automáticamente: liberar con
`release-version` no despliega. La configuración sale de `environments.production` del perfil
(`docs/perfil-de-proyecto.md`). Scripts en `.claude/skills/deploy-production/scripts/`.

## Cuándo usarlo

- Después de liberar una versión a `main`, cuando el usuario pide desplegar a producción.
- Nunca en una cola desatendida: allí NO se despliega; se reporta «despliegue a producción pendiente».

## Pasos

1. `python3 <scripts>/prod_config.py status`.
   - `skipped` ⇒ informar «el proyecto libera solo con git» y terminar (sin error).
   - exit 1 (perfil inválido) o 2 (perfil ilegible) ⇒ informar el motivo y terminar.
2. Mostrar al usuario, con `prod_config.py server`, `repos` y `checks`: servidor, repos con su
   `server_dir` y comprobaciones posteriores al despliegue.
3. **Pedir confirmación explícita** (`AskUserQuestion` en sesión interactiva). Sin un «sí» claro, no
   desplegar. En modo desatendido: no desplegar y reportar pendiente.
4. Por cada repo de `prod_config.py repos` (columna `server_dir`):
   `bash <scripts>/deploy_production.sh --confirmed <server_dir>`.
   Sin `--confirmed` el script se niega (exit 5).
5. Reportar por repo: `RESULT server_dir= prev= sha= status=` y las líneas `CHECK ok|fail <cmd>`.

## Exits de `deploy_production.sh`

| Exit | Significado | Qué hacer |
|---|---|---|
| 0 | Desplegado y comprobaciones ok | Reportar. |
| 1 | Error de configuración o ejecución | Reportar el mensaje; no seguir con otros repos sin avisar. |
| 3 | Omitido (`status=skipped`) | Informar que no aplica. |
| 4 | Comprobaciones fallidas; **revertido** (`rolled_back`) | Avisar: producción sigue en la versión previa (`prev`). |
| 5 | `CONFIRMATION_REQUIRED` | Pedir la confirmación; no reintentar sin ella. |
| 6 | Fallo y **reversa fallida** (`rollback_failed`) | Avisar **con urgencia**: producción puede estar inconsistente; intervención manual. |

## Reglas

- El servidor de producción es distinto al de pruebas (`environments.test`); nunca se mezclan.
- Ningún secreto en archivos ni en el reporte; las claves SSH se referencian por ruta.
- Sin shell con entradas no confiables: los scripts reciben listas de argumentos.
