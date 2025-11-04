# filename: workflow/views_people.py
from rest_framework import viewsets, permissions
from .models_people import EmployeeProfile, PerformanceReview, TrainingRecord
from .serializers_people import EmployeeProfileSerializer, PerformanceReviewSerializer, TrainingRecordSerializer

class IsHROrAdmin(permissions.BasePermission):
    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and (u.is_staff or u.groups.filter(name__in=["HR", "Admin"]).exists()))

class EmployeeProfileViewSet(viewsets.ModelViewSet):
    queryset = EmployeeProfile.objects.select_related("user", "department", "manager").all()
    serializer_class = EmployeeProfileSerializer
    permission_classes = [permissions.IsAuthenticated]
    # 可按需细化：仅 HR/Admin 可写，员工本人可读
    def get_permissions(self):
        if self.action in ["create", "update", "partial_update", "destroy"]:
            return [IsHROrAdmin()]
        return super().get_permissions()

class PerformanceReviewViewSet(viewsets.ModelViewSet):
    queryset = PerformanceReview.objects.select_related("profile", "reviewer").all()
    serializer_class = PerformanceReviewSerializer
    permission_classes = [permissions.IsAuthenticated, IsHROrAdmin]

class TrainingRecordViewSet(viewsets.ModelViewSet):
    queryset = TrainingRecord.objects.select_related("profile").all()
    serializer_class = TrainingRecordSerializer
    permission_classes = [permissions.IsAuthenticated, IsHROrAdmin]