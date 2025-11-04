from rest_framework import serializers
from .models_profile import EmployeeStaticProfile
from .models_timeseries import EmployeeDynamicSnapshot

class EmployeeStaticProfileSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeStaticProfile
        fields = "__all__"

class EmployeeDynamicSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = EmployeeDynamicSnapshot
        fields = "__all__"