"""Render the ORCA input and SLURM sbatch templates from templates/."""

from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader

from . import config


def _env() -> Environment:
    # Plain (non-strict) Undefined on purpose: the templates use bare
    # `{% if rotate_pairs %}` checks for optional fields alongside
    # `| default(...)` filters for others, and both rely on an omitted key
    # being falsy rather than raising. Required fields (nel, norb, mults,
    # nroots, xyz_filename, ...) are validated by the caller instead — see
    # orchestrator._build_input_context.
    # keep_trailing_newline matters: without it Jinja strips the template's
    # final newline and ORCA reads garbage after the last input token
    # (bit us in production: "CANNOT OPEN FILE: <xyz><garbage>").
    return Environment(
        loader=FileSystemLoader(str(config.TEMPLATES_DIR)),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
    )


def render(template_name: str, context: dict) -> str:
    return _env().get_template(template_name).render(**context)


def render_to_file(template_name: str, context: dict, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    content = render(template_name, context)
    if not content.endswith("\n"):
        content += "\n"
    out_path.write_text(content)
    return out_path
