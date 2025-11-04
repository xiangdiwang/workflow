GovFlow Patch Bundle — Audit Trail + Transition API + Filters
Generated: 2025-08-26 05:25:21.089679

This bundle contains drop-in files for the `workflow` app:
- workflow/models.py
- workflow/serializers.py
- workflow/views.py
Plus a `govflow/settings_additions.txt` snippet.

Usage (backup your files first):
1) Copy files into your project:
   - Replace your `workflow/models.py` with the provided one if your models are the same names/fields.
     If you already have RequestAuditLog migrations with `src/dest/comment`, this file keeps that schema.
   - Replace `workflow/serializers.py` and `workflow/views.py`.
   - Review `govflow/settings_additions.txt` and ensure your settings include those lines.
2) Run migrations (should be no-op if models match):
   python manage.py makemigrations
   python manage.py migrate
3) Restart server and test:
   - POST /api/requests/  (creation should write an audit with dest=current status)
   - POST /api/requests/{id}/transition/  (body: { "to": "dept_approve" } etc)
   - GET  /api/requests/{id}/audits/  (audit timeline with src/dest/comment)
   - GET  /api/requests/?search=&ordering=&status= (filters/pagination/sorting)
