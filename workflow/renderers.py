from rest_framework.renderers import BaseRenderer

class EventStreamRenderer(BaseRenderer):
    media_type = 'text/event-stream'
    format = 'event-stream'
    charset = None
    def render(self, data, accepted_media_type=None, renderer_context=None):
        # StreamingHttpResponse 不会走这里，但这能让 DRF 内容协商通过
        return data
