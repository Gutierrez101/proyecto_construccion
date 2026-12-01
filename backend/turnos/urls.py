from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import ServicioViewSet, TurnoViewSet, login_usuario, JornadaViewSet

router = DefaultRouter()
router.register(r'servicios', ServicioViewSet)
router.register(r'turnos', TurnoViewSet)
router.register(r'jornadas', JornadaViewSet, basename='jornada')

urlpatterns = [
    path('login/', login_usuario, name='login'),
    path('', include(router.urls)),
]