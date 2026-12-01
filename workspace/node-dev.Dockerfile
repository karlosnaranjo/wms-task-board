# Imagen genérica para levantar back/front en modo desarrollo dentro de Docker.
# No copia código: los repos se montan como bind mount desde docker-compose.yml,
# así siempre corre la rama que el desarrollador tenga activa en el checkout compartido.
FROM node:20-alpine
WORKDIR /app
