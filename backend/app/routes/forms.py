import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import delete, func, select

from app.deps import ActorDep, DbSession, get_tenant_sheet
from app.config import get_settings
from app.models import (
    CellValue,
    FormField,
    FormSubmission,
    Project,
    Sheet,
    SheetColumn,
    SheetForm,
    SheetRow,
    Workspace,
)
from app.realtime import manager
from app.schemas import (
    FormFieldOut,
    FormSubmissionCreate,
    FormSubmissionOut,
    FormSubmissionUpdate,
    ColumnOut,
    SheetFormCreate,
    SheetFormOut,
    SheetFormUpdate,
)
from app.services.automations import trigger_sheet_automations
from app.services.databricks_state import mark_databricks_state_dirty, persist_databricks_form_state_change
from app.services.forms import (
    ACTIVE_FORM_SYSTEM_COLUMN_MARKERS,
    FORM_SYSTEM_COLUMN_MARKERS,
    attach_columns_to_existing_forms,
    cleanup_legacy_form_timestamp_columns,
)
from app.services.grid import (
    _translate_date_format,
    audit,
    evaluate_formulas,
    next_column_position,
    next_row_position,
    queue_sync_job,
    upsert_cell,
)

router = APIRouter(tags=["forms"])
MAX_FORM_SOURCE_CHOICES = 5000
SUBMITTER_COLUMN_MARKER = "submitted_by"
CHANGES_COLUMN_MARKER = "form_changes"
DEFAULT_FORM_DATE_FORMAT = "MM/DD/YYYY"
DATE_FORMAT_TOKEN_PATTERN = re.compile(r"MMMM|mmmm|MMM|mmm|YYYY|yyyy|YY|yy|MM|mm|DD|dd")
BACKEND_TIMEZONE = ZoneInfo(get_settings().smartpage_backend_timezone)


def _normalize_date_format(value: str | None) -> str:
    format_text = str(value or DEFAULT_FORM_DATE_FORMAT).strip()
    remainder = DATE_FORMAT_TOKEN_PATTERN.sub("", format_text)
    if remainder.strip(" /-.,"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Date format can use MM, MMM, MMMM, DD, YY, or YYYY with spaces and separators.",
        )
    lowered = format_text.lower()
    if "yy" not in lowered or "mm" not in lowered:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Date format must include a month and year, for example MM/YY or DD/MM/YYYY.",
        )
    return format_text


def _parse_formatted_date(value: object, format_text: str) -> str:
    text = str(value or "").strip()
    token_patterns = {
        "MMMM": r"[A-Za-z]+",
        "mmmm": r"[A-Za-z]+",
        "MMM": r"[A-Za-z]{3}",
        "mmm": r"[A-Za-z]{3}",
        "YYYY": r"\d{4}",
        "yyyy": r"\d{4}",
        "YY": r"\d{2}",
        "yy": r"\d{2}",
        "MM": r"\d{2}",
        "mm": r"\d{2}",
        "DD": r"\d{2}",
        "dd": r"\d{2}",
    }
    strict_pattern = DATE_FORMAT_TOKEN_PATTERN.sub(
        lambda match: token_patterns[match.group(0)],
        re.escape(format_text),
    )
    if re.fullmatch(strict_pattern, text) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Enter the date exactly as {format_text}.",
        )
    try:
        return datetime.strptime(text, _translate_date_format(format_text)).date().isoformat()
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Enter a valid date exactly as {format_text}.",
        ) from exc


def _format_form_date(value: object, format_text: str) -> object:
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return value
    return parsed.strftime(_translate_date_format(format_text))


def _is_form_system_column(column: SheetColumn) -> bool:
    return str((column.options or {}).get("smartpage_system") or "") in FORM_SYSTEM_COLUMN_MARKERS


def _ensure_form_system_columns(
    db: DbSession,
    sheet: Sheet,
) -> tuple[dict[str, SheetColumn], list[SheetColumn]]:
    columns = db.scalars(
        select(SheetColumn).where(
            SheetColumn.sheet_id == sheet.id,
            SheetColumn.deleted_at.is_(None),
        )
    ).all()
    used_names = {column.name.casefold() for column in columns}
    system_columns = {
        str((column.options or {}).get("smartpage_system") or ""): column
        for column in columns
        if _is_form_system_column(column)
    }
    specs = [
        (SUBMITTER_COLUMN_MARKER, "Submitted By", "email", 220),
        (CHANGES_COLUMN_MARKER, "Changes", "text", 420),
    ]
    created: list[SheetColumn] = []
    position = next_column_position(db, sheet.id)
    for marker, base_name, column_type, width in specs:
        if marker in system_columns:
            continue
        name = base_name
        suffix = 2
        while name.casefold() in used_names:
            name = f"{base_name} {suffix}"
            suffix += 1
        used_names.add(name.casefold())
        column = SheetColumn(
            sheet_id=sheet.id,
            name=name,
            type=column_type,
            position=position,
            width=width,
            options={"smartpage_system": marker},
        )
        position += 1
        db.add(column)
        db.flush()
        system_columns[marker] = column
        created.append(column)
    return system_columns, created


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _as_backend_time(value: datetime) -> datetime:
    return _as_utc(value).astimezone(BACKEND_TIMEZONE)


def _format_backend_timestamp(value: datetime) -> str:
    return _as_backend_time(value).strftime("%Y-%m-%d %H:%M:%S %Z")


def _form_history_cutoff(
    lookback_days: int = 30,
    reference: datetime | None = None,
) -> datetime:
    now = _as_backend_time(reference or datetime.now(timezone.utc))
    return (now - timedelta(days=max(1, lookback_days))).astimezone(timezone.utc)


def _ensure_form_history_enabled(form: SheetForm) -> None:
    if form.history_edit_enabled:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Historical response editing is disabled for this form.",
    )


def _change_display(value: object) -> str:
    if value is None or value == "" or value == []:
        return "blank"
    if isinstance(value, list):
        text = ", ".join(str(item) for item in value)
    else:
        text = str(value)
    return " ".join(text.split())[:160]


def _has_cell_data(value: object) -> bool:
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, tuple, set)):
        return any(_has_cell_data(item) for item in value)
    if isinstance(value, dict):
        return bool(value)
    return True


def _recover_form_submissions_from_rows(
    db: DbSession,
    form: SheetForm,
    actor: ActorDep,
    cutoff: datetime,
) -> int:
    columns = db.scalars(
        select(SheetColumn).where(
            SheetColumn.sheet_id == form.sheet_id,
            SheetColumn.deleted_at.is_(None),
        )
    ).all()
    submitter_column = next(
        (
            column
            for column in columns
            if str((column.options or {}).get("smartpage_system") or "") == SUBMITTER_COLUMN_MARKER
        ),
        None,
    )
    if submitter_column is None:
        return 0

    field_column_ids = set(
        db.scalars(select(FormField.column_id).where(FormField.form_id == form.id)).all()
    )
    if not field_column_ids:
        return 0

    candidate_rows = db.execute(
        select(SheetRow, CellValue)
        .join(CellValue, CellValue.row_id == SheetRow.id)
        .where(
            SheetRow.sheet_id == form.sheet_id,
            SheetRow.deleted_at.is_(None),
            SheetRow.created_at >= cutoff,
            CellValue.column_id == submitter_column.id,
        )
        .order_by(SheetRow.updated_at.desc(), SheetRow.created_at.desc())
        .limit(500)
    ).all()
    matching_rows = [
        row
        for row, submitter_cell in candidate_rows
        if str(submitter_cell.value or "").strip().casefold() == actor.email.casefold()
    ]
    if not matching_rows:
        return 0

    matching_row_ids = {row.id for row in matching_rows}
    rows_with_form_data = {
        row_id
        for row_id, value in db.execute(
            select(CellValue.row_id, CellValue.value).where(
                CellValue.row_id.in_(matching_row_ids),
                CellValue.column_id.in_(field_column_ids),
            )
        ).all()
        if _has_cell_data(value)
    }
    existing_by_row_id = {
        submission.row_id: submission
        for submission in db.scalars(
            select(FormSubmission).where(FormSubmission.form_id == form.id)
        ).all()
    }
    changed = 0
    for row in matching_rows:
        if row.id not in rows_with_form_data:
            continue
        inserted_at = _as_utc(row.created_at)
        updated_at = _as_utc(row.updated_at or row.created_at)
        submission = existing_by_row_id.get(row.id)
        if submission is None:
            db.add(
                FormSubmission(
                    form_id=form.id,
                    sheet_id=form.sheet_id,
                    row_id=row.id,
                    submitted_by_email=actor.email,
                    created_at=inserted_at,
                    updated_at=updated_at,
                )
            )
            changed += 1
            continue
        if (submission.submitted_by_email or "").casefold() != actor.email.casefold():
            continue
        if _as_utc(submission.created_at) != inserted_at:
            submission.created_at = inserted_at
            changed += 1
        if _as_utc(submission.updated_at or submission.created_at) < updated_at:
            submission.updated_at = updated_at
            changed += 1
    if changed:
        db.commit()
        mark_databricks_state_dirty()
    return changed


def _first_empty_form_row(db: DbSession, sheet_id: str) -> SheetRow | None:
    occupied_row_ids = {
        row_id
        for row_id, value in db.execute(
            select(CellValue.row_id, CellValue.value).where(CellValue.sheet_id == sheet_id)
        ).all()
        if _has_cell_data(value)
    }
    rows = db.scalars(
        select(SheetRow)
        .where(
            SheetRow.sheet_id == sheet_id,
            SheetRow.deleted_at.is_(None),
            SheetRow.hidden.is_(False),
        )
        .order_by(SheetRow.position)
    ).all()
    return next((row for row in rows if row.id not in occupied_row_ids), None)


def _persist_form_definition(form_id: str) -> None:
    """Flush form metadata before success so another app instance can reload it immediately."""
    from app.config import get_settings

    if not get_settings().smartpage_state_sync_enabled:
        return
    if not persist_databricks_form_state_change(form_id):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The form was saved locally, but durable Databricks state could not be updated. Retry Save form.",
        )


def _form_or_404(db: DbSession, form_id: str) -> SheetForm:
    form = db.get(SheetForm, form_id)
    if form is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Form not found.")
    return form


def _source_choices(db: DbSession, field: FormField) -> list[str]:
    if not field.choice_source_sheet_id or not field.choice_source_column_id:
        return []
    rows = db.execute(
        select(CellValue.value, CellValue.display_value)
        .join(SheetRow, SheetRow.id == CellValue.row_id)
        .where(
            CellValue.sheet_id == field.choice_source_sheet_id,
            CellValue.column_id == field.choice_source_column_id,
            SheetRow.deleted_at.is_(None),
        )
        .order_by(SheetRow.position)
    ).all()
    choices: list[str] = []
    seen: set[str] = set()
    for raw_value, display_value in rows:
        values = raw_value if isinstance(raw_value, list) else [display_value or raw_value]
        for value in values:
            if value is None or isinstance(value, (dict, list)):
                continue
            choice = str(value).strip()
            if not choice or choice in seen:
                continue
            seen.add(choice)
            choices.append(choice)
            if len(choices) >= MAX_FORM_SOURCE_CHOICES:
                return choices
    return choices


def _source_metadata(db: DbSession, field: FormField) -> tuple[dict[str, str | None], list[str]]:
    metadata: dict[str, str | None] = {
        "workspace": None,
        "project": None,
        "sheet": None,
        "column": None,
    }
    if not field.choice_source_sheet_id or not field.choice_source_column_id:
        return metadata, []
    source_sheet = db.get(Sheet, field.choice_source_sheet_id)
    source_column = db.scalar(
        select(SheetColumn).where(
            SheetColumn.id == field.choice_source_column_id,
            SheetColumn.sheet_id == field.choice_source_sheet_id,
            SheetColumn.deleted_at.is_(None),
        )
    )
    if source_sheet is None or source_column is None:
        return metadata, []
    project = db.get(Project, source_sheet.project_id) if source_sheet.project_id else None
    workspace = db.get(Workspace, project.workspace_id) if project else None
    metadata.update(
        {
            "workspace": workspace.name if workspace else None,
            "project": project.name if project else None,
            "sheet": source_sheet.name,
            "column": source_column.name,
        }
    )
    return metadata, _source_choices(db, field)


def _form_payload(db: DbSession, form: SheetForm) -> SheetFormOut:
    columns = {
        column.id: column
        for column in db.scalars(
            select(SheetColumn).where(
                SheetColumn.sheet_id == form.sheet_id,
                SheetColumn.deleted_at.is_(None),
            )
        ).all()
    }
    fields = []
    for field in db.scalars(
        select(FormField).where(FormField.form_id == form.id).order_by(FormField.position)
    ).all():
        column = columns.get(field.column_id)
        if column is None or _is_form_system_column(column):
            continue
        source_metadata, source_choices = _source_metadata(db, field)
        choices = source_choices if field.choice_source_sheet_id else (field.choices or [])
        fields.append(
            FormFieldOut(
                id=field.id,
                column_id=field.column_id,
                column_name=column.name,
                label=field.label,
                help_text=field.help_text,
                placeholder=field.placeholder,
                position=field.position,
                required=field.required,
                hidden=field.hidden,
                column_type=column.type,
                column_options=column.options or {},
                control_type=field.control_type or "auto",
                date_format=field.date_format or (column.options or {}).get("date_format") or DEFAULT_FORM_DATE_FORMAT,
                choices=choices,
                choice_source_sheet_id=field.choice_source_sheet_id,
                choice_source_column_id=field.choice_source_column_id,
                choice_source_workspace_name=source_metadata["workspace"],
                choice_source_project_name=source_metadata["project"],
                choice_source_sheet_name=source_metadata["sheet"],
                choice_source_column_name=source_metadata["column"],
                choice_source_count=len(source_choices),
            )
        )
    submission_count = db.scalar(
        select(func.count(FormSubmission.id)).where(FormSubmission.form_id == form.id)
    ) or 0
    return SheetFormOut(
        id=form.id,
        sheet_id=form.sheet_id,
        name=form.name,
        description=form.description,
        confirmation_message=form.confirmation_message,
        submit_button_label=form.submit_button_label,
        is_published=form.is_published,
        history_edit_enabled=form.history_edit_enabled,
        history_edit_window_days=form.history_edit_window_days,
        public_token=form.public_token,
        fields=fields,
        submission_count=submission_count,
        created_at=form.created_at,
        updated_at=form.updated_at,
    )


def _validate_choice_sources(db: DbSession, actor: ActorDep, field_payloads: list) -> None:
    for field_payload in field_payloads:
        source_sheet_id = field_payload.choice_source_sheet_id
        source_column_id = field_payload.choice_source_column_id
        if bool(source_sheet_id) != bool(source_column_id):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Choose both a source sheet and source column for {field_payload.label}.",
            )
        if not source_sheet_id:
            continue
        source_sheet = get_tenant_sheet(db, actor, source_sheet_id)
        source_column = db.scalar(
            select(SheetColumn).where(
                SheetColumn.id == source_column_id,
                SheetColumn.sheet_id == source_sheet.id,
                SheetColumn.deleted_at.is_(None),
            )
        )
        if source_column is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"The selected source column for {field_payload.label} is unavailable.",
            )


def _default_new_column_type(control_type: str) -> str:
    return {
        "dropdown": "list",
        "typeahead": "list",
        "checkboxes": "multi-select",
        "date": "date",
        "date-text": "date",
    }.get(control_type, "text")


def _replace_fields(
    db: DbSession,
    form: SheetForm,
    field_payloads: list,
) -> tuple[list[tuple[SheetColumn, str]], list[SheetColumn]]:
    column_ids = [field.column_id for field in field_payloads if field.column_id]
    if len(column_ids) != len(set(column_ids)):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A sheet column can appear only once in a form.",
        )
    active_columns = db.scalars(
        select(SheetColumn).where(
            SheetColumn.sheet_id == form.sheet_id,
            SheetColumn.deleted_at.is_(None),
        )
    ).all()
    active_columns_by_id = {column.id: column for column in active_columns}
    system_column_ids = {column.id for column in active_columns if _is_form_system_column(column)}
    if system_column_ids.intersection(column_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Form system columns cannot be added as user fields.",
        )
    columns = {column_id: active_columns_by_id[column_id] for column_id in column_ids if column_id in active_columns_by_id}
    if set(columns) != set(column_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="One or more form fields do not belong to this sheet.",
        )
    target_names = {
        field.column_id: field.label.strip()
        for field in field_payloads
        if field.column_id
    }
    seen_names: set[str] = set()
    for column in active_columns:
        target_name = target_names.get(column.id, column.name).casefold()
        if target_name in seen_names:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Form field names must be unique because they also name the sheet columns.",
            )
        seen_names.add(target_name)
    for field_payload in field_payloads:
        if field_payload.column_id:
            continue
        target_name = field_payload.label.strip().casefold()
        if target_name in seen_names:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Form field names must be unique because they also name the sheet columns.",
            )
        seen_names.add(target_name)
    existing_fields = {
        field.column_id: field
        for field in db.scalars(select(FormField).where(FormField.form_id == form.id)).all()
    }
    removed_column_ids = set(existing_fields) - set(column_ids)
    if removed_column_ids:
        db.execute(
            delete(FormField).where(
                FormField.form_id == form.id,
                FormField.column_id.in_(removed_column_ids),
            )
        )
    now = datetime.now(timezone.utc)
    renamed_columns: list[tuple[SheetColumn, str]] = []
    created_columns: list[SheetColumn] = []
    new_column_position = next_column_position(db, form.sheet_id)
    for position, field_payload in enumerate(sorted(field_payloads, key=lambda field: field.position)):
        choices = list(dict.fromkeys(choice.strip() for choice in field_payload.choices if choice.strip()))
        field_label = field_payload.label.strip()
        date_format = _normalize_date_format(field_payload.date_format)
        if field_payload.column_id:
            column = columns[field_payload.column_id]
        else:
            column_type = field_payload.new_column_type or _default_new_column_type(field_payload.control_type)
            options: dict[str, object] = {}
            if column_type == "date" and field_payload.control_type == "date-text":
                options["date_format"] = date_format
            if choices and column_type in {"list", "single-select", "multi-select"}:
                options["choices"] = choices
            column = SheetColumn(
                sheet_id=form.sheet_id,
                name=field_label,
                type=column_type,
                position=new_column_position,
                width=180,
                options=options,
            )
            new_column_position += 1
            db.add(column)
            db.flush()
            field_payload.column_id = column.id
            columns[column.id] = column
            created_columns.append(column)
            attach_columns_to_existing_forms(db, form.sheet_id, [column], exclude_form_id=form.id)
        if column.name != field_label:
            previous_name = column.name
            column.name = field_label
            column.updated_at = now
            renamed_columns.append((column, previous_name))
        if column.type == "date" and field_payload.control_type == "date-text":
            next_options = {**(column.options or {}), "date_format": date_format}
            if next_options != (column.options or {}):
                column.options = next_options
                column.updated_at = now
                if not any(candidate.id == column.id for candidate, _name in renamed_columns):
                    renamed_columns.append((column, column.name))
        if choices and column.type in {"list", "single-select", "multi-select"}:
            column.options = {**(column.options or {}), "choices": choices}
        field = existing_fields.get(field_payload.column_id)
        if field is None:
            field = FormField(form_id=form.id, column_id=field_payload.column_id)
            db.add(field)
        field.label = field_label
        field.help_text = field_payload.help_text
        field.placeholder = field_payload.placeholder
        field.position = position
        field.required = field_payload.required
        field.hidden = field_payload.hidden
        field.control_type = field_payload.control_type
        field.date_format = date_format
        field.choices = choices
        field.choice_source_sheet_id = field_payload.choice_source_sheet_id
        field.choice_source_column_id = field_payload.choice_source_column_id
        field.updated_at = now
    return renamed_columns, created_columns


@router.get("/api/sheets/{sheet_id}/form-source-columns", response_model=list[ColumnOut])
def list_form_source_columns(sheet_id: str, db: DbSession, actor: ActorDep) -> list[SheetColumn]:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    return db.scalars(
        select(SheetColumn)
        .where(
            SheetColumn.sheet_id == sheet.id,
            SheetColumn.deleted_at.is_(None),
            SheetColumn.hidden.is_(False),
        )
        .order_by(SheetColumn.position)
    ).all()


@router.get("/api/sheets/{sheet_id}/forms", response_model=list[SheetFormOut])
def list_forms(sheet_id: str, db: DbSession, actor: ActorDep) -> list[SheetFormOut]:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    forms = db.scalars(
        select(SheetForm).where(SheetForm.sheet_id == sheet.id).order_by(SheetForm.updated_at.desc())
    ).all()
    return [_form_payload(db, form) for form in forms]


@router.post(
    "/api/sheets/{sheet_id}/forms",
    response_model=SheetFormOut,
    status_code=status.HTTP_201_CREATED,
)
def create_form(
    sheet_id: str,
    payload: SheetFormCreate,
    db: DbSession,
    actor: ActorDep,
) -> SheetFormOut:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    form = SheetForm(
        tenant_id=sheet.tenant_id,
        sheet_id=sheet.id,
        name=payload.name.strip(),
        description=payload.description,
        confirmation_message=payload.confirmation_message,
        submit_button_label=payload.submit_button_label,
        is_published=payload.is_published,
        history_edit_enabled=payload.history_edit_enabled,
        history_edit_window_days=payload.history_edit_window_days,
        created_by=actor.user_id,
    )
    db.add(form)
    db.flush()
    columns = db.scalars(
        select(SheetColumn)
        .where(
            SheetColumn.sheet_id == sheet.id,
            SheetColumn.deleted_at.is_(None),
            SheetColumn.hidden.is_(False),
        )
        .order_by(SheetColumn.position)
    ).all()
    form_columns = [column for column in columns if not _is_form_system_column(column)]
    for position, column in enumerate(form_columns):
        db.add(
            FormField(
                form_id=form.id,
                column_id=column.id,
                label=column.name,
                position=position,
                required=column.required,
                date_format=(column.options or {}).get("date_format") or DEFAULT_FORM_DATE_FORMAT,
            )
        )
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "form.created",
        {"form_id": form.id, "name": form.name},
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(form)
    _persist_form_definition(form.id)
    return _form_payload(db, form)


@router.get("/api/forms/public/{public_token}", response_model=SheetFormOut)
def get_public_form(public_token: str, db: DbSession) -> SheetFormOut:
    form = db.scalar(
        select(SheetForm).where(
            SheetForm.public_token == public_token,
            SheetForm.is_published.is_(True),
        )
    )
    if form is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This form is unavailable.")
    return _form_payload(db, form)


def _submission_fields(db: DbSession, form: SheetForm) -> list[FormField]:
    fields = db.scalars(
        select(FormField)
        .where(FormField.form_id == form.id, FormField.hidden.is_(False))
        .order_by(FormField.position)
    ).all()
    columns = {
        column.id: column
        for column in db.scalars(
            select(SheetColumn).where(
                SheetColumn.id.in_([field.column_id for field in fields]),
                SheetColumn.deleted_at.is_(None),
            )
        ).all()
    } if fields else {}
    return [
        field
        for field in fields
        if field.column_id in columns and not _is_form_system_column(columns[field.column_id])
    ]


def _submission_columns(db: DbSession, sheet_id: str) -> dict[str, SheetColumn]:
    return {
        column.id: column
        for column in db.scalars(
            select(SheetColumn).where(
                SheetColumn.sheet_id == sheet_id,
                SheetColumn.deleted_at.is_(None),
            )
        ).all()
    }


def _prepare_submission_values(
    db: DbSession,
    fields: list[FormField],
    columns: dict[str, SheetColumn],
    values: dict[str, object],
) -> dict[str, object]:
    prepared: dict[str, object] = {}
    for field in fields:
        value = values.get(field.column_id)
        if field.required and (value is None or value == "" or value == []):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{field.label} is required.",
            )
        if (
            value not in (None, "", [])
            and field.choice_source_sheet_id
            and field.choice_source_column_id
            and field.control_type in {"dropdown", "checkboxes", "typeahead"}
        ):
            allowed = set(_source_choices(db, field))
            submitted = value if isinstance(value, list) else [value]
            if any(str(item).strip() not in allowed for item in submitted):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Choose a value from the available options for {field.label}.",
                )
        column = columns.get(field.column_id)
        if value not in (None, "", []) and column is not None and column.type == "date" and field.control_type == "date-text":
            value = _parse_formatted_date(value, _normalize_date_format(field.date_format))
        prepared[field.column_id] = value
    return prepared


def _submission_values(
    db: DbSession,
    submission: FormSubmission,
    fields: list[FormField],
    columns: dict[str, SheetColumn],
) -> dict[str, object]:
    cells = {
        cell.column_id: cell
        for cell in db.scalars(select(CellValue).where(CellValue.row_id == submission.row_id)).all()
    }
    values: dict[str, object] = {}
    for field in fields:
        cell = cells.get(field.column_id)
        if cell is None:
            values[field.column_id] = [] if field.control_type == "checkboxes" and field.choices else ""
            continue
        value = cell.value
        column = columns.get(field.column_id)
        if value not in (None, "") and column is not None and column.type == "date" and field.control_type == "date-text":
            value = _format_form_date(value, _normalize_date_format(field.date_format))
        values[field.column_id] = value
    return values


def _submission_out(
    db: DbSession,
    form: SheetForm,
    submission: FormSubmission,
    fields: list[FormField],
    columns: dict[str, SheetColumn],
) -> FormSubmissionOut:
    return FormSubmissionOut(
        id=submission.id,
        row_id=submission.row_id,
        values=_submission_values(db, submission, fields, columns),
        submitted_by_email=submission.submitted_by_email,
        confirmation_message=form.confirmation_message,
        created_at=_as_utc(submission.created_at),
        updated_at=_as_utc(submission.updated_at or submission.created_at),
    )


def _cells_payload(cells: list[CellValue]) -> list[dict[str, object]]:
    return [
        {
            "id": cell.id,
            "row_id": cell.row_id,
            "column_id": cell.column_id,
            "value": cell.value,
            "display_value": cell.display_value,
            "formatting": cell.formatting,
            "version": cell.version,
            "updated_at": _as_utc(cell.updated_at).isoformat(),
        }
        for cell in cells
    ]


@router.post(
    "/api/forms/public/{public_token}/submissions",
    response_model=FormSubmissionOut,
    status_code=status.HTTP_201_CREATED,
)
async def submit_public_form(
    public_token: str,
    payload: FormSubmissionCreate,
    db: DbSession,
    actor: ActorDep,
) -> FormSubmissionOut:
    form = db.scalar(
        select(SheetForm).where(
            SheetForm.public_token == public_token,
            SheetForm.is_published.is_(True),
        )
    )
    if form is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This form is unavailable.")
    sheet = db.get(Sheet, form.sheet_id)
    if sheet is None or sheet.tenant_id != actor.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The destination sheet is unavailable.")
    removed_legacy_columns = cleanup_legacy_form_timestamp_columns(
        db,
        sheet.id,
        actor_user_id=actor.user_id,
    ).get(sheet.id, [])
    fields = _submission_fields(db, form)
    columns = _submission_columns(db, sheet.id)
    prepared_values = _prepare_submission_values(db, fields, columns, payload.values)
    system_columns, created_system_columns = _ensure_form_system_columns(db, sheet)
    columns.update({column.id: column for column in system_columns.values()})
    now = datetime.now(timezone.utc)

    row = _first_empty_form_row(db, sheet.id)
    row_created = row is None
    if row is None:
        row = SheetRow(sheet_id=sheet.id, position=next_row_position(db, sheet.id))
        db.add(row)
        db.flush()
    else:
        row.created_at = now
        row.updated_at = now
    updated_cells: list[CellValue] = []
    for field in fields:
        column = columns.get(field.column_id)
        value = prepared_values.get(field.column_id)
        if column is None or value is None or value == "" or value == []:
            continue
        updated_cells.append(upsert_cell(db, sheet, row, column, value, actor.user_id))
    updated_cells.extend(
        [
            upsert_cell(
                db,
                sheet,
                row,
                system_columns[SUBMITTER_COLUMN_MARKER],
                actor.email,
                actor.user_id,
            ),
            upsert_cell(
                db,
                sheet,
                row,
                system_columns[CHANGES_COLUMN_MARKER],
                f"{_format_backend_timestamp(now)} - Created by {actor.email}.",
                actor.user_id,
            ),
        ]
    )
    queue_sync_job(db, sheet)
    db.flush()
    formula_cells = evaluate_formulas(db, sheet)
    submission = FormSubmission(
        form_id=form.id,
        sheet_id=sheet.id,
        row_id=row.id,
        submitted_by_email=actor.email,
        created_at=now,
        updated_at=now,
    )
    db.add(submission)
    audit(
        db,
        sheet.tenant_id,
        actor.user_id,
        "form.submitted",
        {"form_id": form.id, "submission_id": submission.id, "row_id": row.id, "submitted_by": actor.email},
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(row)
    db.refresh(submission)

    cells_by_id = {cell.id: cell for cell in [*updated_cells, *formula_cells]}
    cells_payload = _cells_payload(list(cells_by_id.values()))
    for column in created_system_columns:
        await manager.broadcast(
            sheet.id,
            {"type": "column.updated", "column": ColumnOut.model_validate(column).model_dump(mode="json")},
        )
    if removed_legacy_columns:
        await manager.broadcast(
            sheet.id,
            {
                "type": "column.updated",
                "column_ids": removed_legacy_columns,
                "sync_status": sheet.sync_status,
            },
        )
    await manager.broadcast(
        sheet.id,
        {
            "type": "row.created" if row_created else "row.updated",
            "rows": [
                {
                    "id": row.id,
                    "position": row.position,
                    "height": row.height,
                    "hidden": row.hidden,
                    "created_at": _as_utc(row.created_at).isoformat(),
                    "updated_at": _as_utc(row.updated_at).isoformat(),
                }
            ],
        },
    )
    if cells_payload:
        await manager.broadcast(
            sheet.id,
            {"type": "cells.updated", "cells": cells_payload, "sync_status": sheet.sync_status},
        )
    runs = trigger_sheet_automations(
        db,
        sheet,
        "row_added",
        actor_user_id=actor.user_id,
        actor_email=actor.email,
        context={"form_id": form.id, "row_id": row.id},
    )
    if runs:
        db.commit()
    return _submission_out(db, form, submission, fields, columns)


@router.get(
    "/api/forms/public/{public_token}/submissions/mine",
    response_model=list[FormSubmissionOut],
)
def list_my_recent_form_submissions(
    public_token: str,
    db: DbSession,
    actor: ActorDep,
) -> list[FormSubmissionOut]:
    form = db.scalar(
        select(SheetForm).where(
            SheetForm.public_token == public_token,
            SheetForm.is_published.is_(True),
        )
    )
    if form is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This form is unavailable.")
    _ensure_form_history_enabled(form)
    sheet = db.get(Sheet, form.sheet_id)
    if sheet is None or sheet.tenant_id != actor.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The destination sheet is unavailable.")
    cutoff = _form_history_cutoff(form.history_edit_window_days)
    _recover_form_submissions_from_rows(db, form, actor, cutoff)
    submissions = db.scalars(
        select(FormSubmission)
        .join(SheetRow, SheetRow.id == FormSubmission.row_id)
        .where(
            FormSubmission.form_id == form.id,
            func.lower(FormSubmission.submitted_by_email) == actor.email.casefold(),
            SheetRow.deleted_at.is_(None),
            SheetRow.created_at >= cutoff,
        )
        .order_by(SheetRow.updated_at.desc(), SheetRow.created_at.desc())
        .limit(200)
    ).all()
    fields = _submission_fields(db, form)
    columns = _submission_columns(db, sheet.id)
    return [_submission_out(db, form, submission, fields, columns) for submission in submissions]


@router.patch(
    "/api/forms/public/{public_token}/submissions/{submission_id}",
    response_model=FormSubmissionOut,
)
async def update_public_form_submission(
    public_token: str,
    submission_id: str,
    payload: FormSubmissionUpdate,
    db: DbSession,
    actor: ActorDep,
) -> FormSubmissionOut:
    form = db.scalar(
        select(SheetForm).where(
            SheetForm.public_token == public_token,
            SheetForm.is_published.is_(True),
        )
    )
    if form is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="This form is unavailable.")
    _ensure_form_history_enabled(form)
    submission = db.scalar(
        select(FormSubmission).where(
            FormSubmission.id == submission_id,
            FormSubmission.form_id == form.id,
        )
    )
    if submission is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The submitted response was not found.")
    if (submission.submitted_by_email or "").casefold() != actor.email.casefold():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the user who submitted this response can edit it.",
        )
    sheet = db.get(Sheet, form.sheet_id)
    row = db.get(SheetRow, submission.row_id)
    if sheet is None or row is None or sheet.tenant_id != actor.tenant_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The submitted response is unavailable.")
    if _as_utc(row.created_at) < _form_history_cutoff(form.history_edit_window_days):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Responses can only be edited within {form.history_edit_window_days} days of submission.",
        )
    removed_legacy_columns = cleanup_legacy_form_timestamp_columns(
        db,
        sheet.id,
        actor_user_id=actor.user_id,
    ).get(sheet.id, [])
    fields = _submission_fields(db, form)
    columns = _submission_columns(db, sheet.id)
    prepared_values = _prepare_submission_values(db, fields, columns, payload.values)
    system_columns, created_system_columns = _ensure_form_system_columns(db, sheet)
    columns.update({column.id: column for column in system_columns.values()})
    existing_cells = {
        cell.column_id: cell
        for cell in db.scalars(select(CellValue).where(CellValue.row_id == row.id)).all()
    }
    metadata_missing = any(
        system_columns[marker].id not in existing_cells
        for marker in ACTIVE_FORM_SYSTEM_COLUMN_MARKERS
    )
    now = datetime.now(timezone.utc)
    updated_cells: list[CellValue] = []
    change_descriptions: list[str] = []
    for field in fields:
        column = columns.get(field.column_id)
        if column is None:
            continue
        value = prepared_values.get(field.column_id)
        previous_cell = existing_cells.get(field.column_id)
        previous_value = previous_cell.value if previous_cell is not None else None
        if previous_value == value:
            continue
        previous_display = previous_cell.display_value if previous_cell is not None else None
        updated_cell = upsert_cell(db, sheet, row, column, value, actor.user_id)
        updated_cells.append(updated_cell)
        change_descriptions.append(
            f"{field.label}: {_change_display(previous_display)} -> {_change_display(updated_cell.display_value)}"
        )

    submitter_column = system_columns[SUBMITTER_COLUMN_MARKER]
    if submitter_column.id not in existing_cells:
        updated_cells.append(upsert_cell(db, sheet, row, submitter_column, actor.email, actor.user_id))
    if change_descriptions or metadata_missing:
        changes_column = system_columns[CHANGES_COLUMN_MARKER]
        previous_log = str(existing_cells.get(changes_column.id).value or "") if existing_cells.get(changes_column.id) else ""
        change_text = "; ".join(change_descriptions) if change_descriptions else "History tracking enabled"
        log_line = f"{_format_backend_timestamp(now)} - {actor.email}: {change_text}."
        updated_cells.append(
            upsert_cell(
                db,
                sheet,
                row,
                changes_column,
                "\n".join(part for part in [previous_log, log_line] if part),
                actor.user_id,
            )
        )
        row.updated_at = now
        submission.updated_at = now
    if updated_cells or created_system_columns:
        queue_sync_job(db, sheet)
    db.flush()
    formula_cells = evaluate_formulas(db, sheet) if change_descriptions else []
    audit(
        db,
        sheet.tenant_id,
        actor.user_id,
        "form.submission.updated",
        {
            "form_id": form.id,
            "submission_id": submission.id,
            "row_id": row.id,
            "changes": change_descriptions,
        },
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(submission)
    cells_by_id = {cell.id: cell for cell in [*updated_cells, *formula_cells]}
    cells_payload = _cells_payload(list(cells_by_id.values()))
    for column in created_system_columns:
        await manager.broadcast(
            sheet.id,
            {"type": "column.updated", "column": ColumnOut.model_validate(column).model_dump(mode="json")},
        )
    if removed_legacy_columns:
        await manager.broadcast(
            sheet.id,
            {
                "type": "column.updated",
                "column_ids": removed_legacy_columns,
                "sync_status": sheet.sync_status,
            },
        )
    if cells_payload:
        await manager.broadcast(
            sheet.id,
            {"type": "cells.updated", "cells": cells_payload, "sync_status": sheet.sync_status},
        )
    runs = (
        trigger_sheet_automations(
            db,
            sheet,
            "cell_changed",
            actor_user_id=actor.user_id,
            actor_email=actor.email,
            context={"form_id": form.id, "row_id": row.id, "cells": cells_payload},
        )
        if change_descriptions
        else []
    )
    if runs:
        db.commit()
    return _submission_out(db, form, submission, fields, columns)


@router.get("/api/forms/{form_id}", response_model=SheetFormOut)
def get_form(form_id: str, db: DbSession, actor: ActorDep) -> SheetFormOut:
    form = _form_or_404(db, form_id)
    get_tenant_sheet(db, actor, form.sheet_id)
    return _form_payload(db, form)


@router.patch("/api/forms/{form_id}", response_model=SheetFormOut)
async def update_form(
    form_id: str,
    payload: SheetFormUpdate,
    db: DbSession,
    actor: ActorDep,
) -> SheetFormOut:
    form = _form_or_404(db, form_id)
    sheet = get_tenant_sheet(db, actor, form.sheet_id, "edit")
    updates = payload.model_dump(exclude_unset=True, exclude={"fields"})
    for key, value in updates.items():
        setattr(form, key, value.strip() if isinstance(value, str) else value)
    renamed_columns: list[tuple[SheetColumn, str]] = []
    created_columns: list[SheetColumn] = []
    if payload.fields is not None:
        _validate_choice_sources(db, actor, payload.fields)
        renamed_columns, created_columns = _replace_fields(db, form, payload.fields)
        if renamed_columns or created_columns:
            queue_sync_job(db, sheet)
            for column in created_columns:
                audit(
                    db,
                    actor.tenant_id,
                    actor.user_id,
                    "column.created",
                    {"column_id": column.id, "name": column.name, "type": column.type, "source": "form"},
                    sheet_id=sheet.id,
                )
            for column, previous_name in renamed_columns:
                audit(
                    db,
                    actor.tenant_id,
                    actor.user_id,
                    "column.updated",
                    {"column_id": column.id, "name": column.name, "previous_name": previous_name},
                    sheet_id=sheet.id,
                )
    form.updated_at = datetime.now(timezone.utc)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "form.updated",
        {"form_id": form.id},
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(form)
    _persist_form_definition(form.id)
    for column in created_columns:
        db.refresh(column)
        await manager.broadcast(
            sheet.id,
            {"type": "column.updated", "column": ColumnOut.model_validate(column).model_dump(mode="json")},
        )
    for column, _previous_name in renamed_columns:
        db.refresh(column)
        await manager.broadcast(
            sheet.id,
            {"type": "column.updated", "column": ColumnOut.model_validate(column).model_dump(mode="json")},
        )
    return _form_payload(db, form)


@router.delete("/api/forms/{form_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_form(form_id: str, db: DbSession, actor: ActorDep) -> Response:
    form = _form_or_404(db, form_id)
    sheet = get_tenant_sheet(db, actor, form.sheet_id, "edit")
    form_name = form.name
    db.delete(form)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "form.deleted",
        {"form_id": form_id, "name": form_name},
        sheet_id=sheet.id,
    )
    db.commit()
    _persist_form_definition(form_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
