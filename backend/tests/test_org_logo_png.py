"""F1: an organization logo may be PNG (checked by its real bytes, not just the name); it comes back as a data: URI that the payslip and
invoice templates embed. Lazy app.* imports (tests/conftest.py)."""
import asyncio
import io
from types import SimpleNamespace

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def _upload(db, org, name, ctype, data):
    from fastapi import UploadFile
    from starlette.datastructures import Headers
    from app.modules.organizations import router

    f = UploadFile(file=io.BytesIO(data), filename=name, headers=Headers({"content-type": ctype}))
    user = SimpleNamespace(id=7, role="org_admin", organization_id=org.id)
    return asyncio.run(router.upload_my_organization_logo(file=f, current_user=user, db=db))


def test_png_logo_is_accepted_and_served_as_a_png_data_uri(db, organization):
    from app.modules.organizations import router

    _upload(db, organization, "logo.png", "image/png", PNG)
    db.refresh(organization)
    assert organization.logo_path.endswith(".png")
    assert router._read_logo_data_uri(organization.logo_path).startswith("data:image/png;base64,")


def test_a_renamed_non_png_file_is_refused(db, organization):
    import pytest
    from app.core.exceptions import BadRequestException

    with pytest.raises(BadRequestException, match="not a valid PNG"):
        _upload(db, organization, "logo.png", "image/png", b"GIF89a-not-a-png")
    with pytest.raises(BadRequestException, match="not a valid JPG"):
        _upload(db, organization, "logo.jpg", "image/jpeg", b"not-a-jpeg")


def test_an_oversize_or_unknown_type_is_refused(db, organization):
    import pytest
    from app.core.exceptions import BadRequestException

    with pytest.raises(BadRequestException):
        _upload(db, organization, "logo.gif", "image/gif", b"GIF89a")
    with pytest.raises(BadRequestException, match="2 MB"):
        _upload(db, organization, "logo.png", "image/png", PNG + b"0" * (2 * 1024 * 1024))
