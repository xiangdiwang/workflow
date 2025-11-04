from django.contrib.auth import get_user_model
from rest_framework import serializers
User = get_user_model()

def _get_profile(user):
    for name in ("employee_static_profile","employeestaticprofile",
                 "static_profile","staticprofile","profile"):
        p = getattr(user, name, None)
        if p:
            return p
    return None

class UserMiniSerializer(serializers.ModelSerializer):
    full_name = serializers.SerializerMethodField()
    avatar_url = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id","username","first_name","last_name","email","full_name","avatar_url")

    def get_full_name(self, obj):
        fn = getattr(obj, "get_full_name", None)
        return fn() if callable(fn) else (f"{obj.first_name} {obj.last_name}".strip() or obj.username)

    def get_avatar_url(self, obj):
        request = self.context.get("request")
        file = getattr(obj, "avatar", None)
        if not file:
            prof = _get_profile(obj)
            if prof and getattr(prof, "avatar", None):
                file = prof.avatar
        if not file:
            return None
        url = file.url if hasattr(file, "url") else str(file)
        return request.build_absolute_uri(url) if request else url
