"""Представление объектов НВОС в отчётах. Исходная карточка не меняется."""
from __future__ import annotations

from copy import copy

from ecodoc.core import applicability, site_profile as SP
from ecodoc.core.models import Issue


def _selection(ctx, allow_legal):
    primary, address, notes = SP.document_site(ctx)
    if not allow_legal and SP.GAP_ADDRESS_SUBSTITUTED in notes:
        address = ""
        notes = [x for x in notes if x != SP.GAP_ADDRESS_SUBSTITUTED]
        notes.append("Укажите фактический адрес объекта. Юридический адрес не прошёл проверку.")
    return primary, address, notes


def objects(ctx, *, with_address=True, allow_legal=True):
    """Сохраняем состав формы. Первым идёт объект шапки и одиночных полей."""
    rows = applicability.report_objects(ctx)
    primary, address, _ = _selection(ctx, allow_legal)
    if primary is not None:
        for i, obj in enumerate(rows):
            if obj is primary:
                rows.pop(i)
                if with_address and address != obj.address:
                    obj = copy(obj)
                    obj.address = address
                rows.insert(0, obj)
                break
    return rows


def issues(ctx, *, warn_skipped=False, allow_legal=True):
    """Подстановки и границы расчёта. Некоторые формы сами называют пропущенные объекты."""
    primary, address, notes = _selection(ctx, allow_legal)
    own = str(getattr(primary, "address", "") or "").strip()
    if primary is not None and address and not own and address == SP.manual_address(ctx):
        notes.append(f"у объекта нет адреса — подставлен адрес площадки из карточки: {address}")
    rows = applicability.report_objects(ctx)
    if len(rows) > 1:
        chosen = primary or rows[0]
        single = SP.GAP_SEVERAL_OBJECTS.format(code=str(chosen.code or "").strip())
        notes = [x for x in notes if x != single]
        notes.append("В базе несколько записей об объектах. Для одиночных полей выбран объект "
                     f"«{chosen.code or chosen.name or '—'}». Показатели по объектам автоматически "
                     "не разделены. Проверьте состав данных для каждой площадки.")
        for obj in rows:
            if obj is not chosen and not str(obj.address or "").strip():
                notes.append(f"У объекта «{obj.code or obj.name or '—'}» не указан адрес. "
                             "Адрес выбранной площадки к нему не относится.")
    result = [Issue("warning", "адрес объекта", note) for note in dict.fromkeys(notes)]
    if warn_skipped:
        for obj in ctx.objects or []:
            if not any(obj is row for row in rows):
                result.append(Issue(
                    "warning", "объект",
                    f"В перечень объектов на учёте не включена запись «{obj.name or obj.code or '—'}» "
                    "без действительного кода НВОС. Расчёт включает все записи об отходах площадки."))
    return result
