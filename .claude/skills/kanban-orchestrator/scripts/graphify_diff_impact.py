#!/usr/bin/env python3
"""MCP server: impacto de un diff de git sobre el grafo de graphify.

Cierra el hueco que graphify-mcp no cubre: graphify tiene `affected` (impacto
reverso) solo por CLI, no como tool MCP, y no tiene nada que arranque desde un
diff de git. Este server toma los archivos cambiados de una rama/worktree,
los mapea a nodos del grafo por `source_file`, y llama al `affected` real de
graphify por cada uno, fusionando resultados.

Requiere el extra mcp de graphify: `uv tool install "graphify[mcp]"` (o el paquete
equivalente que use este proyecto).

**Nota de puesta en marcha para este proyecto**: a diferencia del repo del que este
mecanismo se portó, aquí NO hay todavía ningún repo de servicio real ni un grafo
extraído — `GRAPHIFY_BIN`/`DEFAULT_GRAPH` de abajo se resuelven de forma relativa (binario
por PATH, grafo en `graphify-out/graph.json` en la raíz del workspace, hermano de este
repo), pero el grafo en sí hay que construirlo (`graphify extract . --code-only
--no-gitignore --no-cluster` desde la raíz del workspace) y esta tool MCP hay que
registrarla de nuevo para este proyecto antes de que sirva de algo. Hasta entonces, tratar
esta tool como no disponible (ver la nota de "saltar sin bloquear" en SKILL.md), no como
un bug.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

# Raíz de este repo = 4 niveles arriba de este archivo
# (.../task-board/.claude/skills/kanban-orchestrator/scripts/graphify_diff_impact.py)
_REPO_ROOT = Path(__file__).resolve().parents[4]
# El workspace (donde vivirían graphify-out/ y los repos de servicio) es el padre de este repo.
_WORKSPACE_ROOT = _REPO_ROOT.parent

GRAPHIFY_BIN = shutil.which("graphify") or str(Path.home() / ".local" / "bin" / "graphify")
DEFAULT_GRAPH = str(_WORKSPACE_ROOT / "graphify-out" / "graph.json")


def _load_file_index(graph_path: str) -> dict[str, list[str]]:
    data = json.loads(Path(graph_path).read_text())
    index: dict[str, list[str]] = {}
    for node in data.get("nodes", []):
        source_file = node.get("source_file")
        node_id = node.get("id")
        if source_file and node_id:
            index.setdefault(source_file, []).append(node_id)
    return index


def _git_changed_files(repo_path: str, base_ref: str) -> list[str]:
    result = subprocess.run(
        ["git", "-C", repo_path, "diff", "--name-only", f"{base_ref}...HEAD"],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


_GRAPH_CACHE: dict = {}


def _networkx_graph(graph_path: str):
    """Carga el grafo UNA sola vez por proceso (graph.json pesa ~56 MB: leerlo por cada nodo,
    como hacía el CLI `graphify affected` lanzado una vez por nodo, costaba ~9 s × cientos de
    nodos = ~20 min por tarjeta). None si graphify no se puede importar (se usa el CLI)."""
    if graph_path not in _GRAPH_CACHE:
        try:
            from graphify.affected import load_graph
            _GRAPH_CACHE[graph_path] = load_graph(Path(graph_path))
        except Exception:  # noqa: BLE001 - sin graphify importable: respaldo por CLI
            _GRAPH_CACHE[graph_path] = None
    return _GRAPH_CACHE[graph_path]


def _run_affected(node_id: str, graph_path: str, depth: int) -> str:
    graph = _networkx_graph(graph_path)
    if graph is not None:
        try:
            from graphify.affected import DEFAULT_AFFECTED_RELATIONS, format_affected
            return format_affected(graph, node_id, relations=DEFAULT_AFFECTED_RELATIONS, depth=depth)
        except Exception as exc:  # noqa: BLE001
            return f"(error consultando {node_id}: {exc})"
    # Respaldo lento: un proceso por nodo (solo si el import en proceso no funcionó).
    result = subprocess.run(
        [GRAPHIFY_BIN, "affected", node_id, "--graph", graph_path, "--depth", str(depth)],
        capture_output=True,
        text=True,
    )
    return result.stdout if result.returncode == 0 else f"(error consultando {node_id}: {result.stderr.strip()})"


def diff_impact(repo_dir_name: str, repo_path: str, base_ref: str = "main", depth: int = 2, graph_path: str = DEFAULT_GRAPH) -> str:
    """repo_dir_name: prefijo tal como aparece en source_file del grafo (ej. el nombre del
    repo de backend real de este proyecto, una vez que exista).
    repo_path: ruta real en disco del repo/worktree a diffear (puede ser un worktree en .dev-wt/).
    """
    try:
        changed = _git_changed_files(repo_path, base_ref)
    except subprocess.CalledProcessError as exc:
        return f"No se pudo obtener el diff de git en {repo_path} contra {base_ref}: {exc.stderr}"

    if not changed:
        return f"Sin cambios detectados en {repo_path} contra {base_ref}."

    if not Path(graph_path).exists():
        return (
            f"No existe el grafo en {graph_path}. Este proyecto todavía no tiene un grafo de "
            "graphify extraído — correr `graphify extract . --code-only --no-gitignore "
            "--no-cluster` desde la raíz del workspace una vez que haya al menos un repo de "
            "servicio real."
        )

    file_index = _load_file_index(graph_path)
    lines = [f"Archivos cambiados en {repo_dir_name} (base {base_ref}): {len(changed)}"]
    seen_targets: set[str] = set()
    any_mapped = False

    for rel_path in changed:
        graph_path_key = f"{repo_dir_name}/{rel_path}"
        node_ids = file_index.get(graph_path_key)
        if not node_ids:
            lines.append(f"\n- {rel_path}: no está indexado en el grafo (archivo nuevo, o fuera de lo que cubre graphify) — sin impacto conocido.")
            continue
        any_mapped = True
        lines.append(f"\n- {rel_path} ({len(node_ids)} nodo(s) en el grafo):")
        for node_id in node_ids:
            affected_text = _run_affected(node_id, graph_path, depth)
            new_lines = 0
            for out_line in affected_text.splitlines():
                if out_line.startswith("- "):
                    if out_line not in seen_targets:
                        seen_targets.add(out_line)
                        lines.append(f"  {out_line}")
                        new_lines += 1
            if new_lines == 0 and "Affected nodes" not in affected_text:
                lines.append(f"  (sin impacto adicional detectado para {node_id})")

    if not any_mapped:
        lines.append("\nNinguno de los archivos cambiados está indexado — el grafo puede estar desactualizado (correr `graphify extract . --code-only --no-gitignore --no-cluster`) o el cambio cae fuera de lo cubierto por .graphifyignore.")

    lines.append(f"\nTotal de nodos afectados distintos: {len(seen_targets)}")
    return "\n".join(lines)


def _serve() -> None:
    import asyncio

    from mcp import types
    from mcp.server import Server
    from mcp.server.stdio import stdio_server

    server = Server("graphify-diff-impact")

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(
                name="diff_impact",
                description=(
                    "Dado un repo de este proyecto y una rama/worktree con cambios sin mergear, "
                    "devuelve qué otros archivos/piezas del sistema dependen de lo que cambió "
                    "(impacto reverso vía el grafo de graphify). Usar antes de cerrar una tarjeta "
                    "del Kanban que ya tiene código escrito, para confirmar que no se rompe nada "
                    "fuera del alcance de la tarjeta. Requiere que el grafo ya esté extraído para "
                    "este proyecto — ver la nota de puesta en marcha al inicio del script."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "repo_dir_name": {
                            "type": "string",
                            "description": "Nombre del repo tal como aparece en el workspace (ej. el nombre real del repo de backend de este proyecto).",
                        },
                        "repo_path": {
                            "type": "string",
                            "description": "Ruta real en disco del repo o worktree a revisar (ej. un path bajo .dev-wt/).",
                        },
                        "base_ref": {
                            "type": "string",
                            "description": "Rama base contra la que comparar (default: main).",
                        },
                        "depth": {
                            "type": "integer",
                            "description": "Profundidad de impacto reverso a recorrer (default: 2).",
                        },
                    },
                    "required": ["repo_dir_name", "repo_path"],
                },
            )
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
        if name != "diff_impact":
            return [types.TextContent(type="text", text=f"Tool desconocido: {name}")]
        try:
            text = diff_impact(
                repo_dir_name=arguments["repo_dir_name"],
                repo_path=arguments["repo_path"],
                base_ref=arguments.get("base_ref", "main"),
                depth=int(arguments.get("depth", 2)),
            )
            return [types.TextContent(type="text", text=text)]
        except Exception as exc:  # noqa: BLE001 - se reporta al agente, no se cae el server
            return [types.TextContent(type="text", text=f"Error en diff_impact: {exc}")]

    async def main() -> None:
        async with stdio_server() as streams:
            await server.run(streams[0], streams[1], server.create_initialization_options())

    asyncio.run(main())


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--cli":
        # Modo de prueba manual: graphify_diff_impact.py --cli <repo_dir_name> <repo_path> [base_ref] [depth]
        print(diff_impact(
            repo_dir_name=sys.argv[2],
            repo_path=sys.argv[3],
            base_ref=sys.argv[4] if len(sys.argv) > 4 else "main",
            depth=int(sys.argv[5]) if len(sys.argv) > 5 else 2,
        ))
    else:
        _serve()
