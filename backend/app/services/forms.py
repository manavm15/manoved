from collections import defaultdict

from sqlalchemy import delete, select, update

from app.models import AutomationRule, CellValue, FormField, Sheet, SheetColumn, SheetForm, View

ACTIVE_FORM_SYSTEM_COLUMN_MARKERS = {"submitted_by", "form_changes"}
LEGACY_FORM_TIMESTAMP_COLUMN_MARKERS = {"form_inserted_at", "form_updated_at"}
FORM_SYSTEM_COLUMN_MARKERS = ACTIVE_FORM_SYSTEM_COLUMN_MARKERS | LEGACY_FORM_TIMESTAMP_COLUMN_MARKERS


def cleanup_legacy_form_timestamp_columns(
    db,
    sheet_id: str | None = None,
    *,
    actor_user_id: str | None = None,
) -> dict[str, list[str]]:
    """Remove obsolete form timestamp columns without touching user-created columns."""
    statement = select(SheetColumn).where(SheetColumn.deleted_at.is_(None))
    if sheet_id:
        statement = statement.where(SheetColumn.sheet_id == sheet_id)
    legacy_columns = [
        column
        for column in db.scalars(statement).all()
        if str((column.options or {}).get("smartpage_system") or "")
        in LEGACY_FORM_TIMESTAMP_COLUMN_MARKERS
    ]
    if not legacy_columns:
        return {}

    column_ids = [column.id for column in legacy_columns]
    removed_by_sheet: dict[str, list[str]] = defaultdict(list)
    for column in legacy_columns:
        removed_by_sheet[column.sheet_id].append(column.id)

    db.execute(delete(CellValue).where(CellValue.column_id.in_(column_ids)))
    db.execute(delete(FormField).where(FormField.column_id.in_(column_ids)))
    db.execute(
        update(FormField)
        .where(FormField.choice_source_column_id.in_(column_ids))
        .values(choice_source_sheet_id=None, choice_source_column_id=None)
    )
    db.execute(
        update(AutomationRule)
        .where(AutomationRule.trigger_column_id.in_(column_ids))
        .values(trigger_column_id=None)
    )
    db.execute(
        update(AutomationRule)
        .where(AutomationRule.condition_column_id.in_(column_ids))
        .values(condition_column_id=None)
    )
    db.execute(delete(SheetColumn).where(SheetColumn.id.in_(column_ids)))

    from app.services.grid import audit, queue_sync_job

    for affected_sheet_id, removed_ids in removed_by_sheet.items():
        sheet = db.get(Sheet, affected_sheet_id)
        if sheet is None:
            continue
        queue_sync_job(db, sheet)
        audit(
            db,
            sheet.tenant_id,
            actor_user_id,
            "columns.deleted",
            {
                "column_ids": removed_ids,
                "source": "legacy_form_timestamp_cleanup",
            },
            sheet_id=sheet.id,
        )
        remaining_columns = db.scalars(
            select(SheetColumn)
            .where(SheetColumn.sheet_id == sheet.id, SheetColumn.deleted_at.is_(None))
            .order_by(SheetColumn.position, SheetColumn.created_at)
        ).all()
        for position, column in enumerate(remaining_columns):
            column.position = position
        for view in db.scalars(select(View).where(View.sheet_id == sheet.id)).all():
            removed = set(removed_ids)
            view.hidden_columns = [column_id for column_id in view.hidden_columns or [] if column_id not in removed]
            view.filters = [item for item in view.filters or [] if item.get("column_id") not in removed]
            view.sorts = [item for item in view.sorts or [] if item.get("column_id") not in removed]

    return dict(removed_by_sheet)


def attach_columns_to_existing_forms(
    db,
    sheet_id: str,
    columns: list[SheetColumn],
    *,
    exclude_form_id: str | None = None,
) -> int:
    """Make new sheet columns available, but hidden, on existing forms."""
    available_columns = [
        column
        for column in columns
        if str((column.options or {}).get("smartpage_system") or "") not in FORM_SYSTEM_COLUMN_MARKERS
    ]
    if not available_columns:
        return 0

    forms = db.scalars(select(SheetForm).where(SheetForm.sheet_id == sheet_id)).all()
    created = 0
    for form in forms:
        if form.id == exclude_form_id:
            continue
        existing_fields = db.scalars(
            select(FormField).where(FormField.form_id == form.id).order_by(FormField.position)
        ).all()
        existing_column_ids = {field.column_id for field in existing_fields}
        position = max((field.position for field in existing_fields), default=-1) + 1
        for column in available_columns:
            if column.id in existing_column_ids:
                continue
            db.add(
                FormField(
                    form_id=form.id,
                    column_id=column.id,
                    label=column.name,
                    position=position,
                    required=column.required,
                    hidden=True,
                    date_format=(column.options or {}).get("date_format") or "MM/DD/YYYY",
                )
            )
            existing_column_ids.add(column.id)
            position += 1
            created += 1
    return created
