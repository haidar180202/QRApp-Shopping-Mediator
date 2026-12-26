from django import forms
from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html

from .models import QRCode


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


admin.site.site_header = "Pengelolaan akses QRIS"
admin.site.site_title = "Admin QRIS"
admin.site.index_title = "Akun dan QRIS"
