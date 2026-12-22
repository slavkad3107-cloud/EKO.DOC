"""Места ввода — словами окна, одно место для всех генераторов.

Тексты для пользователя (пробелы gaps(), пометки черновика «[требуется: …]»,
предупреждения форм) называют, где вписать недостающее, так, как это место
подписано в окне программы (ecodoc/gui/index.html), а не ключом базы
(extra.approver.fio, extra['ndv']…): ключ пользователь в окне не видит.

* JSON_PLACE — раздел «Расширенно: все поля в формате JSON» вкладки ОБЪЕКТ:
  для настроек, у которых нет поля в окне. Голые слова «в формате JSON» не
  говорят, какую запись вписать, — для таких настроек текст строится
  json_place(<название настройки>, <образец записи>).
* SITE_CARD — блок «Карточка площадки» вкладки ОБЪЕКТ (gui siteCardHtml):
  поля подписанта филиала, группы суммации проекта НДВ, адрес оператора по
  договору на отходы; site_card_field(<подпись>) — «вкладка ОБЪЕКТ →
  «Карточка площадки» → «<подпись>»».
* *_FIELD — подписи полей окна, как они напечатаны в окне (контрактный тест
  сверяет их с index.html); *_SHORT — короткая форма той же подписи для
  текста пробела («ФИО подписанта»), начало подписи окна.

Ключи базы остаются в комментариях и docstring модулей, в тексты для
пользователя не печатаются."""
from __future__ import annotations

# ── разделы и вкладки окна ───────────────────────────────────────────────────

OBJECT_TAB = "ОБЪЕКТ"
JSON_SECTION = "Расширенно: все поля в формате JSON"
SITE_CARD_SECTION = "Карточка площадки"

#: раздел ручной правки данных площадки (настройки без поля в окне)
JSON_PLACE = f"вкладка {OBJECT_TAB} → «{JSON_SECTION}»"
#: блок «Карточка площадки» вкладки ОБЪЕКТ
SITE_CARD = f"вкладка {OBJECT_TAB} → «{SITE_CARD_SECTION}»"

# ── поля «Карточки площадки» (подписи — как в окне) ──────────────────────────

# подписант грифа «УТВЕРЖДАЮ» и подписей филиала (core/approver; ключи
# extra.approver.position / fio / basis)
APPROVER_POSITION_FIELD = "Должность подписанта (полностью, как в грифе; строки — с новой строки)"
APPROVER_FIO_FIELD = "ФИО подписанта (как подписывает)"
APPROVER_BASIS_FIELD = "Основание полномочий подписанта"
APPROVER_POSITION_SHORT = "Должность подписанта"
APPROVER_FIO_SHORT = "ФИО подписанта"
APPROVER_BASIS_SHORT = "Основание полномочий подписанта"
# группы суммации проекта НДВ (ключи extra.ndv.summation_groups,
# summation_groups_auto — development/ndv_project)
NDV_SUMMATION_FIELD = "Проект НДВ: группы суммации (табл. 2.4.5)"
NDV_SUMMATION_SHORT = "Проект НДВ: группы суммации"
# адрес оператора по договору на отходы (ключ extra.waste_contracts[].address —
# development/pnoolr, заявка НВОС)
WASTE_OPERATOR_ADDRESS_FIELD = "Договоры на отходы: адрес оператора"
WASTE_OPERATOR_ADDRESS_SHORT = WASTE_OPERATOR_ADDRESS_FIELD

#: подписи окна → короткая форма для текста (контрактный тест: короткая
#: форма — начало подписи, подпись есть в index.html)
FIELDS = {APPROVER_POSITION_FIELD: APPROVER_POSITION_SHORT,
          APPROVER_FIO_FIELD: APPROVER_FIO_SHORT,
          APPROVER_BASIS_FIELD: APPROVER_BASIS_SHORT,
          NDV_SUMMATION_FIELD: NDV_SUMMATION_SHORT,
          WASTE_OPERATOR_ADDRESS_FIELD: WASTE_OPERATOR_ADDRESS_SHORT}


def site_card_field(label: str) -> str:
    """Место ввода поля «Карточки площадки»: «вкладка ОБЪЕКТ → «Карточка
    площадки» → «<label>»» (label — подпись окна или её короткая форма)."""
    label = str(label or "").strip()
    return f"{SITE_CARD} → «{label}»" if label else SITE_CARD


def json_place(what: str, sample: str = "") -> str:
    """Место ввода настройки, у которой нет поля в окне: «<what> — в данных
    площадки (вкладка ОБЪЕКТ → «Расширенно: все поля в формате JSON»), запись
    вида <sample>». what — человеческое название настройки («дата
    утверждения ПНООЛР»), sample — короткий образец записи JSON
    ('"pnoolr": {"approved": "ДД.ММ.ГГГГ"}'), по которому видно, что
    вписать; пустой sample — без хвоста «запись вида …»."""
    what = str(what or "").strip()
    sample = str(sample or "").strip()
    head = f"{what} — в данных площадки ({JSON_PLACE})" if what else f"в данных площадки ({JSON_PLACE})"
    return head + (f", запись вида {sample}" if sample else "")
