from pathlib import Path

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import QRCode


def accessible_qr_codes(user):
    qr_codes = QRCode.objects.all()
    if user.is_staff and (
        user.has_perm("portal.view_qrcode") or user.has_perm("portal.change_qrcode")
    ):
        return qr_codes
    return qr_codes.filter(is_active=True, allowed_users=user)


@never_cache
@login_required
@require_safe
def dashboard(request):
    qr_codes = accessible_qr_codes(request.user).filter(is_active=True)
    return render(request, "portal/dashboard.html", {"qr_codes": qr_codes})


@never_cache
@login_required
@require_safe
def qris_image(request, pk):
    qr_code = get_object_or_404(accessible_qr_codes(request.user), pk=pk)
    try:
        image = qr_code.image.open("rb")
    except FileNotFoundError as error:
        raise Http404("Gambar tidak tersedia.") from error
    content_type = "image/png" if Path(image.name).suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(image, content_type=content_type)
