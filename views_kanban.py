# workflow/views_kanban.py
from rest_framework import viewsets, permissions, decorators, response
from .models_meetings import Task
from .serializers_meetings import TaskSerializer

class IsAuthed(permissions.IsAuthenticated):
    pass

class TaskViewSet(viewsets.ModelViewSet):
    queryset = Task.objects.all()
    serializer_class = TaskSerializer
    permission_classes = [IsAuthed]

    def get_queryset(self):
        qs = super().get_queryset()
        team_id = self.request.query_params.get("team_id")
        if team_id:
            qs = qs.filter(team_id=team_id)
        return qs

    @decorators.action(detail=False, methods=["get"], url_path="board")
    def board(self, request):
        team_id = request.query_params.get("team_id")
        qs = self.get_queryset()
        if team_id:
            qs = qs.filter(team_id=team_id)
        data = {"todo": [], "doing": [], "done": []}
        for t in qs:
            data[t.status].append(TaskSerializer(t).data)
        return response.Response({"columns": data})