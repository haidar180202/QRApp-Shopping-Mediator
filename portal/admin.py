from django import forms
from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import ListenerDevice, NotificationEvent, QRCode, WhatsAppDelivery


class QRCodeAdminForm(forms.ModelForm):
    class Meta:
        model = QRCode
        fields = "__all__"
        widgets = {"image": forms.FileInput(attrs={"accept": "image/png,image/jpeg"})}


@admin.register(QRCode)
class QRCodeAdmin(admin.ModelAdmin):
    form = QRCodeAdminForm
    list_display = ("merchant_name", "nmid", "is_active", "created_at")
    list_filter = ("is_active",)
    search_fields = ("merchant_name", "nmid", "allowed_users__username")
    filter_horizontal = ("allowed_users",)
    readonly_fields = ("preview", "created_at")
    fields = ("merchant_name", "nmid", "image", "preview", "is_active", "allowed_users", "created_at")

    @admin.display(description="Pratinjau privat")
    def preview(self, obj):
        if not obj or not obj.pk:
            return "Simpan QRIS untuk melihat pratinjau."
        return format_html(
            '<a href="{}" target="_blank" rel="noopener">Buka gambar QRIS</a>',
            reverse("portal:qris_image", args=[obj.pk]),
        )


@admin.register(ListenerDevice)
class ListenerDeviceAdmin(admin.ModelAdmin):
    list_display = ("device_id", "qr_code", "package_name", "is_active")
    list_filter = ("is_active",)
    search_fields = ("device_id", "qr_code__merchant_name")
    readonly_fields = ("created_at",)

    def get_readonly_fields(self, request, obj=None):
        # Revoke and register a new device instead of silently remapping its event history.
        return self.readonly_fields + (("device_id", "qr_code", "package_name") if obj else ())


@admin.register(NotificationEvent)
class NotificationEventAdmin(admin.ModelAdmin):
    list_display = ("event_id", "qr_code", "device", "kind", "received_at")
    list_filter = ("kind",)
    search_fields = ("event_id", "device__device_id")
    readonly_fields = tuple(field.name for field in NotificationEvent._meta.fields)
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(WhatsAppDelivery)
class WhatsAppDeliveryAdmin(admin.ModelAdmin):
    list_display = ("id", "event", "status", "attempt_count", "last_error", "sent_at")
    list_filter = ("status",)
    readonly_fields = tuple(field.name for field in WhatsAppDelivery._meta.fields)
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.site_header = "Pengelolaan akses QRIS"
admin.site.site_title = "Admin QRIS"
admin.site.index_title = "Akun dan QRIS"
