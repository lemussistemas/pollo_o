from django.urls import path

from .views_auth import (
    MobileAssignedVehicleView,
    MobileCategoryListView,
    MobileCustomerDetailView,
    MobileCustomerListCreateView,
    MobileGeneralProductListView,
    MobileLoginView,
    MobileLogoutView,
    MobileMeView,
    MobileProductListView,
    MobileRefreshView,
    MobileRouteConfigView,
)
from .views_inventory import (
    MobileEncargoEstadoView,
    MobileEncargoListView,
    MobileSolicitudCargaListCreateView,
    MobileSpecialProductRequestListCreateView,
    MobileTransferConfirmView,
    MobileTransferFinishView,
    MobileTransferListCreateView,
    MobileVehicleInventoryView,
)
from .views_invoices import (
    MobileInvoiceBatchSyncView,
    MobileInvoiceCreateView,
    MobileSyncStatusView,
)

urlpatterns = [
    path("auth/login/", MobileLoginView.as_view(), name="mobile-auth-login"),
    path("auth/refresh/", MobileRefreshView.as_view(), name="mobile-auth-refresh"),
    path("auth/logout/", MobileLogoutView.as_view(), name="mobile-auth-logout"),
    path("users/me/", MobileMeView.as_view(), name="mobile-users-me"),
    path("products/", MobileProductListView.as_view(), name="mobile-products"),
    path("products/general/", MobileGeneralProductListView.as_view(), name="mobile-products-general"),
    path("categories/", MobileCategoryListView.as_view(), name="mobile-categories"),
    path("customers/", MobileCustomerListCreateView.as_view(), name="mobile-customers"),
    path("customers/<int:pk>/", MobileCustomerDetailView.as_view(), name="mobile-customer-detail"),
    path("route/config/", MobileRouteConfigView.as_view(), name="mobile-route-config"),
    path("vehicles/assigned/", MobileAssignedVehicleView.as_view(), name="mobile-vehicle-assigned"),
    path("inventory/vehicle/", MobileVehicleInventoryView.as_view(), name="mobile-vehicle-inventory"),
    path("transfers/", MobileTransferListCreateView.as_view(), name="mobile-transfers"),
    path("transfers/<int:carga_id>/confirm/", MobileTransferConfirmView.as_view(), name="mobile-transfer-confirm"),
    path("transfers/<int:carga_id>/finish/", MobileTransferFinishView.as_view(), name="mobile-transfer-finish"),
    path("requests/", MobileSolicitudCargaListCreateView.as_view(), name="mobile-requests"),
    path("special-requests/", MobileSpecialProductRequestListCreateView.as_view(), name="mobile-special-requests"),
    path("tasks/", MobileEncargoListView.as_view(), name="mobile-tasks"),
    path("tasks/<int:pk>/status/", MobileEncargoEstadoView.as_view(), name="mobile-task-status"),
    path("invoices/", MobileInvoiceCreateView.as_view(), name="mobile-invoice-create"),
    path("invoices/batch/", MobileInvoiceBatchSyncView.as_view(), name="mobile-invoice-batch"),
    path("sync/status/", MobileSyncStatusView.as_view(), name="mobile-sync-status"),
]
