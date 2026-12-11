# DockScope

**Docker TUI + CLI con modo solo lectura por defecto, logs en vivo, métricas y auditoría.**

DockScope es una herramienta de terminal para inspeccionar contenedores Docker sin convertir la operación en una cadena de comandos dispersos. Está construida con **Textual**, **Rich** y el **Docker SDK**, y evoluciona el proyecto [`pretty-docker`](https://github.com/bi0punk/pretty-docker).

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python)](https://python.org)
[![Textual](https://img.shields.io/badge/Textual-8.x-7300E6?logo=textual)](https://textual.textualize.io/)
[![Rich](https://img.shields.io/badge/Rich-13.x-F7A81B)](https://rich.readthedocs.io/)
[![Docker SDK](https://img.shields.io/badge/Docker%20SDK-7.x-2496ED?logo=docker)](https://docker-py.readthedocs.io/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

## Características

- **TUI interactiva**: tabla de contenedores, detalle, logs y métricas en una sola vista.
- **CLI scriptable**: listado en tabla o JSON, logs, métricas y acciones.
- **Solo lectura por defecto**: ninguna operación muta contenedores sin `--allow-actions`.
- **Acciones protegidas**: `start`, `stop` y `restart` requieren flag explícito y confirmación.
- **Logs**: tail configurable y modo `--follow` en CLI; auto-refresh en la TUI.
- **Métricas**: CPU, memoria, red, block I/O y PIDs desde `container.stats()`.
- **Filtros**: por texto, estado, imagen y proyecto `docker compose`.
- **Auditoría**: JSONL append-only con permisos `0600` para listados, logs, métricas y acciones.
- **Sin `shell=True`**: todo pasa por el Docker SDK.
- **Tests y CI**: pytest con Docker mockeado, ruff y build.

## Modelo de seguridad

DockScope nace en **modo solo lectura**:

| Operación | Por defecto | Requiere |
|---|---|---|
| Listar, inspeccionar, logs, métricas | Permitido | — |
| `start`, `stop`, `restart` | Bloqueado | `--allow-actions` + confirmación |
| Auditoría | Activa | — |

El acceso al socket Docker es equivalente a acceso root sobre el host. Ejecuta DockScope solo con usuarios de confianza y revisa el archivo de auditoría:

```bash
tail -f ~/.local/state/dockscope/audit.jsonl
```

## Arquitectura

```mermaid
flowchart TD
    subgraph Entradas
        CLI[dockscope · CLI]
        TUI[dockscope-tui · Textual]
    end

    CLI --> OPS[docker_ops]
    TUI --> OPS
    OPS --> SDK[Docker SDK]
    SDK --> ENGINE[(Docker Engine)]

    OPS --> LIST[list_containers]
    OPS --> LOGS[get/stream logs]
    OPS --> STATS[get_container_stats]
    OPS --> ACTION[container_action]

    LIST --> MODELS[ContainerInfo]
    STATS --> SMODELS[ContainerStats]
    MODELS --> RICH[Rich: tabla / JSON]
    MODELS --> TX[Textual: tabla + detalle]
    SMODELS --> TX
    LOGS --> TX
    ACTION --> AUDIT[(Audit JSONL 0600)]
```

## Stack

| Componente | Tecnología |
|---|---|
| Lenguaje | Python 3.10+ |
| TUI | Textual >= 8.0 |
| CLI / formato | Rich >= 13.0 |
| Docker | Docker SDK >= 7.0 |
| Tests | pytest + mocks |
| CI | GitHub Actions + ruff + build |

## Estructura

```text
dockscope/
├── dockscope/
│   ├── __init__.py          # versión
│   ├── models.py            # ContainerInfo, ContainerStats, PortMapping
│   ├── formatting.py        # bytes / porcentajes
│   ├── audit.py             # JSONL append-only 0600
│   ├── docker_ops.py        # Docker SDK, filtros, logs, stats, acciones
│   ├── cli.py               # dockscope
│   └── tui.py               # dockscope-tui
├── tests/
├── .github/workflows/ci.yml
├── .env.example
├── pyproject.toml
├── README.md
└── LICENSE
```

## Instalación

Con `pipx` desde el repositorio:

```bash
pipx install git+https://github.com/bi0punk/dockscope.git
```

Desde fuente:

```bash
git clone https://github.com/bi0punk/dockscope.git
cd dockscope
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Requisitos: Python 3.10+, Docker Engine en ejecución y permisos sobre el socket Docker.

## Uso

### TUI

```bash
dockscope-tui
```

Atajos:

| Tecla | Acción |
|---|---|
| `r` | Refrescar contenedores |
| `l` | Cargar logs del contenedor seleccionado |
| `m` | Cargar métricas |
| `s` / `x` | Start / stop (solo con `--allow-actions`) |
| `Ctrl+R` | Restart (solo con `--allow-actions`) |
| `q` | Salir |

La barra superior permite filtrar por nombre, imagen, estado o proyecto compose. La pestaña **Logs** y **Métricas** se refrescan automáticamente.

Con acciones habilitadas:

```bash
dockscope-tui --allow-actions
```

### CLI

Listado:

```bash
dockscope
dockscope --json
dockscope --running
dockscope --filter nginx
dockscope --state running --image postgres
dockscope --compose mi-proyecto
```

Logs:

```bash
dockscope logs mi-contenedor --tail 100
dockscope logs mi-contenedor --follow
```

Métricas:

```bash
dockscope stats mi-contenedor
dockscope stats mi-contenedor --json
```

Acciones (solo con flag explícito):

```bash
dockscope action mi-contenedor restart --allow-actions
dockscope action mi-contenedor stop --allow-actions --yes
```

## Auditoría

Cada operación registra una línea JSON:

```json
{"ts":"2026-12-11T12:00:00+00:00","action":"action","target":"mi-contenedor","result":"ok","detail":{"action":"restart","state":"running"}}
```

Ruta por defecto: `~/.local/state/dockscope/audit.jsonl` (permisos `0600`). Configurable con `DOCKSCOPE_AUDIT_LOG` o `--audit-log`.

## Configuración

| Variable | Default | Uso |
|---|---|---|
| `DOCKSCOPE_AUDIT_LOG` | `~/.local/state/dockscope/audit.jsonl` | Ruta del JSONL |
| `DOCKSCOPE_REFRESH_SECONDS` | `2` | Refresco de la TUI |
| `DOCKSCOPE_LOG_TAIL` | `200` | Líneas de log |

Copia `.env.example` si quieres documentar tu configuración local.

## Tests y CI

```bash
pip install -e ".[dev]"
ruff check .
pytest -q --cov=dockscope --cov-report=term-missing
python -m build
```

La suite usa mocks del Docker SDK: no necesita un daemon Docker para correr.

## Roadmap

- Agrupación por proyecto compose y vistas plegables.
- Exportación de métricas a Prometheus/OpenTelemetry.
- Eventos de Docker (`docker events`) en vivo.
- Búsqueda en logs y resaltado de errores.
- Perfiles de configuración y temas.
- Empaquetado en PyPI y binarios standalone.

## Licencia

MIT. Ver [LICENSE](LICENSE).

DockScope es una evolución de `pretty-docker`, reutilizando su enfoque de TUI/CLI con Textual, Rich y Docker SDK.
