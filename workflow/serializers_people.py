# filename: workflow/serializers_people.py
from rest_framework import serializers
from .models_people import (
    EmployeeProfile, Dependent, LanguageProficiency, JobChangeHistory,
    PerformanceReview, TrainingRecord, SkillTag, Certification
)

class SkillTagSerializer(serializers.ModelSerializer):
    class Meta:
        model = SkillTag
        fields = ["id", "name"]

class CertificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Certification
        fields = ["id", "name", "issuer", "valid_from", "valid_to"]

class DependentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Dependent
        fields = ["id", "relation", "birth_date", "note"]

class LanguageProficiencySerializer(serializers.ModelSerializer):
    class Meta:
        model = LanguageProficiency
        fields = ["id", "language", "level"]

class PerformanceReviewSerializer(serializers.ModelSerializer):
    reviewer_name = serializers.CharField(source="reviewer.username", read_only=True)
    class Meta:
        model = PerformanceReview
        fields = ["id", "period", "kpi_score", "grade", "reviewer", "reviewer_name", "comments", "created_at"]

class TrainingRecordSerializer(serializers.ModelSerializer):
    class Meta:
        model = TrainingRecord
        fields = ["id", "title", "provider", "hours", "finished_at"]

class EmployeeProfileSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.username", read_only=True)
    dependents = DependentSerializer(many=True, required=False)
    languages = LanguageProficiencySerializer(many=True, required=False)
    skills = SkillTagSerializer(many=True, required=False)
    certifications = CertificationSerializer(many=True, required=False)

    class Meta:
        model = EmployeeProfile
        fields = [
            "id", "user", "user_name", "department", "manager",
            "birth_date", "gender", "marital_status", "education_level",
            "has_children", "children_count", "children_ages",
            "job_title", "job_category", "job_level",
            "hire_date", "probation_end", "total_experience_years",
            "city", "hometown", "commute_minutes",
            "salary_band", "bonus_ratio_pct", "kpi_score_current",
            "skills", "certifications", "dependents", "languages",
            "created_at", "updated_at"
        ]

    def create(self, validated_data):
        dep_data = validated_data.pop("dependents", [])
        lang_data = validated_data.pop("languages", [])
        skills = validated_data.pop("skills", [])
        certs = validated_data.pop("certifications", [])
        profile = EmployeeProfile.objects.create(**validated_data)
        # M2M 需要先保存再 set
        if skills:
            skill_ids = []
            for s in skills:
                obj, _ = SkillTag.objects.get_or_create(name=s.get("name"))
                skill_ids.append(obj.id)
            profile.skills.set(skill_ids)
        if certs:
            cert_ids = []
            for c in certs:
                obj = Certification.objects.create(**c)
                cert_ids.append(obj.id)
            profile.certifications.set(cert_ids)
        for d in dep_data:
            Dependent.objects.create(profile=profile, **d)
        for l in lang_data:
            LanguageProficiency.objects.create(profile=profile, **l)
        return profile

    def update(self, instance, validated_data):
        dep_data = validated_data.pop("dependents", None)
        lang_data = validated_data.pop("languages", None)
        skills = validated_data.pop("skills", None)
        certs = validated_data.pop("certifications", None)
        for k, v in validated_data.items():
            setattr(instance, k, v)
        instance.save()
        if skills is not None:
            skill_ids = []
            for s in skills:
                obj, _ = SkillTag.objects.get_or_create(name=s.get("name"))
                skill_ids.append(obj.id)
            instance.skills.set(skill_ids)
        if certs is not None:
            instance.certifications.clear()
            for c in certs:
                obj = Certification.objects.create(**c)
                instance.certifications.add(obj)
        if dep_data is not None:
            instance.dependents.all().delete()
            for d in dep_data:
                Dependent.objects.create(profile=instance, **d)
        if lang_data is not None:
            instance.languages.all().delete()
            for l in lang_data:
                LanguageProficiency.objects.create(profile=instance, **l)
        return instance