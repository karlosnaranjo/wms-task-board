---
description: Actualiza un producto derivado a una versión nueva de kreanet-base, bloque por bloque
argument-hint: [--to vX.Y.Z] [--base-src <ruta|url de la base>]
---

Actualiza los repos `back` y `front` del producto a la versión de la base indicada en `$ARGUMENTS` (por omisión,
la última etiqueta). Se hace **repo por repo** y con un commit por repo. Usa `task-board/tasks/_scripts/sync_base.py`
(ejecutado dentro de cada repo del producto, con `--base-src` apuntando al repo de la base correspondiente).

Flujo, en cada repo (`back`, luego `front`):

1. `python3 <task-board>/tasks/_scripts/sync_base.py list --base-src <base> [--to vX.Y.Z]`. Si imprime
   `SEGURIDAD: actualizar todos los productos`, trátalo como prioritario y avísalo en el resumen.
2. Por cada bloque `n` listado: `sync_base.py apply --block <n> --base-src <base> [--to vX.Y.Z]`. Los cambios quedan
   sin commit. Exit 3 = conflictos: resuélvelos (marcas `<<<<<<<`) conservando la intención del producto.
3. Tras cada bloque corre las pruebas del repo, solo las relacionadas con el bloque (por ejemplo
   `docker compose exec -T back npm test -- <patrón>`; en front el equivalente). Nunca la suite completa.
4. `src/products/index.ts` nunca se aplica por parche: mezcla a mano los cambios de la base conservando los
   registros del producto. No toques `src/products/<producto>/` ni ningún archivo de la base fuera de lo que
   `apply` aplicó; lo ignorado con aviso (otros `src/products/*`) se deja como está.
5. Al terminar los bloques: `sync_base.py finish --base-src <base> --to vX.Y.Z` (escribe `BASE_VERSION`; falla con
   exit 3 si quedan marcas de conflicto). Haz el commit del repo: `chore(base): update to kreanet-base vX.Y.Z`.

Para generar la tarjeta de actualización: `sync_base.py card --base-src <base> --to vX.Y.Z --product <codigo>`.
