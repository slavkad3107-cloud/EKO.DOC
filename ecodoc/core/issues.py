"""Замечания печатной формы для окна, командной строки и пакета к подаче."""
from __future__ import annotations


def _render_issues(report) -> list[dict]:
    """Предупреждения, возникшие при самом рендере формы (report.
    render_issues — журнал учёта отходов: бланк из «Формы», состав отхода,
    не напечатанный в графу 7 прил. 1), в виде out['issues'] {level, field,
    message}; у формы без render_issues — []. Общий помощник окна
    (api_generate) и командной строки (cli._cmd_generate), В-049."""
    out: list[dict] = []
    for i in getattr(report, "render_issues", None) or []:
        msg = str(getattr(i, "message", "") or "").strip()
        if msg:
            out.append({"level": str(getattr(i, "level", "") or "warning"),
                        "field": str(getattr(i, "field", "") or ""), "message": msg})
    return out


def _add_issues(out: dict, extra: list[dict]) -> None:
    """Дописать замечания extra в out['issues'] без повторов."""
    if not extra:
        return
    have = out.setdefault("issues", [])
    seen = {(i.get("level"), i.get("field"), i.get("message")) for i in have if isinstance(i, dict)}
    for i in extra:
        k = (i.get("level"), i.get("field"), i.get("message"))
        if k not in seen:
            seen.add(k)
            have.append(i)


def render_issues_unique(report) -> list[dict]:
    """Замечания самого рендера формы (_render_issues) без повторов по
    (level, field, message) — одна выдача для окна (api_generate), командной
    строки (cli._cmd_generate) и пакета к подаче (submit/package.
    build_package): код ФККО, записанный в базе двумя записями, давал в
    командной строке одну и ту же строку дважды, а пакет замечаний рендера не
    читал совсем (волна ЗП-9, GEN7-5, М7-50)."""
    out: dict = {}
    _add_issues(out, _render_issues(report))
    return out.get("issues", [])
