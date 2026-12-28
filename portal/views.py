from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from django import forms
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.template.loader import render_to_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_safe

from .models import NotificationEvent, QRCode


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


def accessible_events(user):
    events = NotificationEvent.objects.select_related("qr_code", "device")
    if user.is_staff and user.has_perm("portal.view_notificationevent"):
        return events
    return events.filter(qr_code__is_active=True, qr_code__allowed_users=user)


class EventHistoryFilter(forms.Form):
    merchant = forms.ModelChoiceField(label="Merchant", queryset=QRCode.objects.none(), required=False, empty_label="Semua merchant")
    start = forms.DateField(label="Dari tanggal", required=False, input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date"}))
    end = forms.DateField(label="Sampai tanggal", required=False, input_formats=["%Y-%m-%d"], widget=forms.DateInput(attrs={"type": "date"}))
    kind = forms.ChoiceField(label="Sumber / status", required=False, choices=[("", "Semua sumber"), *NotificationEvent.Kind.choices])
    page = forms.IntegerField(min_value=1, max_value=1_000_000, required=False, widget=forms.HiddenInput)

    def __init__(self, *args, merchants, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["merchant"].queryset = merchants

    def clean(self):
        data = super().clean()
        start, end = data.get("start"), data.get("end")
        for field in ("start", "end"):
            if data.get(field) and not 1970 <= data[field].year <= 9998:
                self.add_error(field, "Gunakan tahun 1970 sampai 9998.")
        if start and end and start > end:
            raise forms.ValidationError("Tanggal awal tidak boleh setelah tanggal akhir.")
        return data


@never_cache
@login_required
@require_safe
def notifications(request):
    events = accessible_events(request.user).order_by("-received_at", "-pk")[:20]
    if request.GET.get("fragment") == "1":
        return JsonResponse({"html": render_to_string("portal/_event_list.html", {"events": events}, request=request)})
    return render(request, "portal/events.html", {"events": events, "is_history": False})


@never_cache
@login_required
@require_safe
def history(request):
    events = accessible_events(request.user).order_by("-received_at", "-pk")
    merchants = QRCode.objects.filter(pk__in=events.values("qr_code_id")).order_by("merchant_name", "pk")
    form = EventHistoryFilter(request.GET or None, merchants=merchants)
    valid = not form.is_bound or form.is_valid()
    if any(len(value) > 64 for _, values in request.GET.lists() for value in values):
        form.add_error(None, "Nilai filter terlalu panjang.")
        valid = False
    if any(len(request.GET.getlist(field)) > 1 for field in form.fields):
        form.add_error(None, "Setiap filter hanya boleh diberikan sekali.")
        valid = False
    page_number = 1
    if form.is_bound and valid:
        data = form.cleaned_data
        if data["merchant"]:
            events = events.filter(qr_code=data["merchant"])
        if data["kind"]:
            events = events.filter(kind=data["kind"])
        jakarta = ZoneInfo("Asia/Jakarta")
        if data["start"]:
            events = events.filter(received_at__gte=datetime.combine(data["start"], time.min, tzinfo=jakarta))
        if data["end"]:
            events = events.filter(received_at__lte=datetime.combine(data["end"], time.max, tzinfo=jakarta))
        page_number = data["page"] or 1
    if not valid:
        events = events.none()
    page = Paginator(events, 25).get_page(page_number)
    query = request.GET.copy()
    query.pop("page", None)
    return render(request, "portal/events.html", {
        "events": page, "page_obj": page, "filter_form": form,
        "filter_query": query.urlencode(), "is_history": True,
    }, status=200 if valid else 400)
