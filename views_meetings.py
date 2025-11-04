# workflow/views_meetings.py
from rest_framework import viewsets, permissions, decorators, response, status
from .models_meetings import Meeting, MeetingActionItem
from .serializers_meetings import (
    MeetingSerializer, MeetingDetailSerializer, MeetingActionItemSerializer
)

class IsAuthed(permissions.IsAuthenticated):
    pass

class MeetingViewSet(viewsets.ModelViewSet):
    queryset = Meeting.objects.all()
    permission_classes = [IsAuthed]

    def get_serializer_class(self):
        if self.action in ("retrieve",):
            return MeetingDetailSerializer
        return MeetingSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        team_id = self.request.query_params.get("team_id")
        if team_id:
            qs = qs.filter(team_id=team_id)
        return qs

    def perform_create(self, serializer):
        obj = serializer.save(created_by=self.request.user)
        # add participants if provided via participant_ids handled in serializer
        return obj

    @decorators.action(detail=True, methods=["post"], url_path="notes")
    def update_notes(self, request, pk=None):
        m = self.get_object()
        m.notes = request.data.get("notes", m.notes)
        m.save(update_fields=["notes"])
        return response.Response({"ok": True})

    @decorators.action(detail=True, methods=["post"], url_path="action-items")
    def add_action_item(self, request, pk=None):
        m = self.get_object()
        ser = MeetingActionItemSerializer(data=request.data)
        ser.is_valid(raise_exception=True)
        item = ser.save(meeting=m, created_by=request.user)
        return response.Response(MeetingActionItemSerializer(item).data, status=status.HTTP_201_CREATED)