import os
import firebase_admin
from firebase_admin import credentials, messaging

from django.conf import settings
from django.utils import timezone
from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.db import transaction, IntegrityError

from rest_framework import viewsets, status
from rest_framework.decorators import api_view, permission_classes, action
from rest_framework.permissions import AllowAny, IsAuthenticated, BasePermission
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.authtoken.models import Token

from .models import Servicio, Turno, Jornada
from .serializers import ServicioSerializer, TurnoSerializer, JornadaSerializer

# Inicializar Firebase Admin SDK
if not firebase_admin._apps:
    cred_path = os.path.join(settings.BASE_DIR, 'secrets', 'firebase-admin.json')
    if os.path.exists(cred_path):
        cred = credentials.Certificate(cred_path)
        firebase_admin.initialize_app(cred)


@api_view(['POST'])
@permission_classes([AllowAny])
def login_usuario(request):
    username = request.data.get('username')
    password = request.data.get('password')
    user = authenticate(username=username, password=password)

    if user is not None:
        token, _ = Token.objects.get_or_create(user=user)
        return Response({
            'token': token.key,
            'username': user.username,
            'is_superuser': user.is_superuser,
            'is_staff': user.is_staff
        })
    return Response({'error': 'Usuario o contraseña incorrectos'}, status=status.HTTP_401_UNAUTHORIZED)


class ServicioViewSet(viewsets.ModelViewSet):
    queryset = Servicio.objects.all()
    serializer_class = ServicioSerializer

    def get_queryset(self):
        if self.request.user.is_authenticated and self.request.user.is_superuser:
            return Servicio.objects.all()
        return Servicio.objects.filter(activo=True)

    def get_permissions(self):
        if self.action in ['list', 'retrieve']:
            return [AllowAny()]
        return [IsAuthenticated(), SoloAdmin()]

    def perform_destroy(self, instance):
        if instance.turnos.filter(estado='PENDIENTE').exists():
            raise ValidationError({'error': 'No se puede eliminar un servicio con turnos pendientes.'})
        if instance.turnos.exists():
            instance.activo = False
            instance.save(update_fields=['activo'])
        else:
            instance.delete()


class SoloAdmin(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_superuser)


class PersonalAtencion(BasePermission):
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated)


class SinAcceso(BasePermission):
    def has_permission(self, request, view):
        return False


class TurnoViewSet(viewsets.ModelViewSet):
    queryset = Turno.objects.all().order_by('id')
    serializer_class = TurnoSerializer

    def get_permissions(self):
        # El ciudadano puede crear su turno y consultar su posición en la fila sin iniciar sesión
        if self.action in ['create', 'estado_cola', 'cancelar']:
            return [AllowAny()]
        if self.action in ['list', 'retrieve', 'llamar_siguiente', 'actualizar_estado', 'atender']:
            return [IsAuthenticated(), PersonalAtencion()]
        return [SinAcceso()]

    def get_queryset(self):
        queryset = Turno.objects.all().order_by('id')
        if self.action == 'list':
            fecha = self.request.query_params.get('fecha')
            servicio = self.request.query_params.get('servicio')
            estado = self.request.query_params.get('estado')
            if fecha:
                queryset = queryset.filter(fecha_creacion__date=fecha)
            if servicio:
                queryset = queryset.filter(servicio_id=servicio)
            if estado:
                queryset = queryset.filter(estado=estado)
        return queryset

    @action(detail=True, methods=['patch'], permission_classes=[AllowAny])
    def cancelar(self, request, pk=None):
        turno = self.get_object()
        identificacion = str(request.data.get('ciudadano_identificacion', '')).strip()
        nombre = str(request.data.get('ciudadano_nombre', '')).strip()
        if not identificacion or not nombre or identificacion != turno.ciudadano_identificacion or nombre.casefold() != turno.ciudadano_nombre.casefold():
            return Response({'error': 'Los datos no corresponden al titular del turno.'}, status=status.HTTP_403_FORBIDDEN)
        if turno.estado != 'PENDIENTE':
            return Response({'error': 'Solo se pueden cancelar turnos pendientes.'}, status=status.HTTP_400_BAD_REQUEST)
        turno.estado = 'CANCELADO'
        turno.save(update_fields=['estado'])
        self._notificar_avance_cola(turno.servicio_id)
        return Response(TurnoSerializer(turno).data)

    @action(detail=True, methods=['patch'])
    def atender(self, request, pk=None):
        turno = self.get_object()
        if (
            turno.jornada_id is None or
            turno.jornada.estado != 'ABIERTA'
        ):
            return Response(
                {
                    'error': 'No se puede modificar el turno porque su jornada está cerrada.'
                },
                status=status.HTTP_409_CONFLICT
            )
        if turno.estado not in ['LLAMANDO', 'EN_ATENCION']:
            return Response({'error': 'Solo se puede atender un turno llamado o en atención.'}, status=status.HTTP_400_BAD_REQUEST)
        turno.estado = 'COMPLETADO'
        turno.fecha_atencion = timezone.now()
        turno.empleado = request.user
        turno.save(update_fields=['estado', 'fecha_atencion', 'empleado'])
        return Response(TurnoSerializer(turno).data)

    def _enviar_push_individual(self, token, titulo, cuerpo):
        if not token or not firebase_admin._apps:
            return
        try:
            mensaje = messaging.Message(
                notification=messaging.Notification(
                    title=titulo,
                    body=cuerpo,
                ),
                webpush=messaging.WebpushConfig(
                    notification=messaging.WebpushNotification(
                        icon="/icons/icon-192.png",
                        badge="/icons/icon-192.png",
                        vibrate=[200, 100, 200, 100, 200],
                        require_interaction=True
                    )
                ),
                token=token,
            )
            messaging.send(mensaje)
        except Exception as e:
            print(f"Error enviando notificación individual: {e}")

    def _notificar_avance_cola(self, servicio_id):
        """Notifica a todos los turnos PENDIENTES de un servicio cuántos turnos faltan antes que ellos."""
        if not firebase_admin._apps:
            return

        pendientes = Turno.objects.filter(
            servicio_id=servicio_id,
            estado='PENDIENTE'
        ).order_by('id')

        mensajes = []
        for posicion, turno_pendiente in enumerate(pendientes):
            if not turno_pendiente.fcm_token:
                continue

            if posicion == 0:
                cuerpo = f"Turno {turno_pendiente.codigo_turno}: ¡Prepárate! Eres el siguiente en ser atendido."
            elif posicion == 1:
                cuerpo = f"Turno {turno_pendiente.codigo_turno}: Falta 1 turno antes que el tuyo."
            else:
                cuerpo = f"Turno {turno_pendiente.codigo_turno}: Faltan {posicion} turnos antes que el tuyo."

            mensajes.append(
                messaging.Message(
                    notification=messaging.Notification(
                        title="Avance de la fila",
                        body=cuerpo,
                    ),
                    webpush=messaging.WebpushConfig(
                        notification=messaging.WebpushNotification(
                            icon="/icons/icon-192.png",
                            badge="/icons/icon-192.png",
                            vibrate=[150, 100, 150],
                        )
                    ),
                    token=turno_pendiente.fcm_token,
                )
            )

        if mensajes:
            try:
                messaging.send_each(mensajes)
            except Exception as e:
                print(f"Error enviando notificaciones masivas de cola: {e}")

    # API PÚBLICA PARA EL CIUDADANO: Consultar posición y avance de la fila
    @action(detail=True, methods=['get'], permission_classes=[AllowAny])
    def estado_cola(self, request, pk=None):
        turno = self.get_object()

        # Turno que está siendo llamado o atendido actualmente en el mismo servicio
        turno_actual = (
            Turno.objects.filter(
                servicio=turno.servicio,
                estado__in=['LLAMANDO', 'EN_ATENCION']
            )
            .order_by('-id')
            .first()
        )

        # Calcular cuántos turnos pendientes fueron creados antes que este turno
        if turno.estado == 'PENDIENTE':
            turnos_adelante = Turno.objects.filter(
                servicio=turno.servicio,
                estado='PENDIENTE',
                id__lt=turno.id
            ).count()
        else:
            turnos_adelante = 0

        # Mensaje descriptivo según el estado y posición
        if turno.estado == 'LLAMANDO':
            mensaje = "¡ES TU TURNO! Acércate a la ventanilla de atención."
        elif turno.estado == 'EN_ATENCION':
            mensaje = "Estás siendo atendido en este momento."
        elif turno.estado == 'COMPLETADO':
            mensaje = "Tu trámite ha finalizado. ¡Gracias por tu visita!"
        elif turno.estado == 'CANCELADO':
            mensaje = "Este turno fue cancelado."
        elif turnos_adelante == 0:
            mensaje = "¡Prepárate! Eres el siguiente en ser llamado."
        elif turnos_adelante == 1:
            mensaje = "Falta 1 turno antes que el tuyo."
        else:
            mensaje = f"Faltan {turnos_adelante} turnos antes que el tuyo."

        return Response({
            "id": turno.id,
            "codigo_turno": turno.codigo_turno,
            "ciudadano_nombre": turno.ciudadano_nombre,
            "servicio_nombre": turno.servicio.nombre,
            "estado": turno.estado,
            "turnos_adelante": turnos_adelante,
            "turno_actual": turno_actual.codigo_turno if turno_actual else "En espera",
            "mensaje": mensaje
        })

        # ACCIÓN DEL EMPLEADO: Llamar al siguiente turno
    @action(detail=False, methods=['post'], url_path='llamar_siguiente')
    def llamar_siguiente(self, request):

        servicio_id = request.data.get('servicio_id')

        try:
            servicio_id = int(servicio_id)
        except (TypeError, ValueError):
            return Response(
                {'error': 'Debes seleccionar un servicio válido.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            servicio = Servicio.objects.get(
                id=servicio_id,
                activo=True
            )
        except Servicio.DoesNotExist:
            return Response(
                {'error': 'El servicio no existe o está desactivado.'},
                status=status.HTTP_404_NOT_FOUND
            )

        with transaction.atomic():

            jornada = Jornada.objects.select_for_update().filter(
                estado='ABIERTA'
            ).first()

            if not jornada:
                return Response(
                    {'error': 'No puedes llamar turnos porque la jornada está cerrada.'},
                    status=status.HTTP_409_CONFLICT
                )

            turno = Turno.objects.select_for_update().filter(
                servicio=servicio,
                jornada=jornada,
                estado='PENDIENTE'
            ).order_by('id').first()

            if not turno:
                return Response(
                    {
                        'mensaje': 'No hay ciudadanos pendientes para este servicio.'
                    },
                    status=status.HTTP_404_NOT_FOUND
                )

            turno.estado = 'LLAMANDO'
            turno.empleado = request.user

            turno.save(
                update_fields=['estado', 'empleado']
            )

        # Las notificaciones se ejecutan después de guardar el turno.
        self._enviar_push_individual(
            token=turno.fcm_token,
            titulo='¡Es tu turno!',
            cuerpo=(
                f'Turno {turno.codigo_turno}: '
                'Por favor acércate a la ventanilla.'
            )
        )

        self._notificar_avance_cola(servicio.id)

        return Response(
            TurnoSerializer(turno).data,
            status=status.HTTP_200_OK
        )


    def perform_create(self, serializer):
        with transaction.atomic():
            jornada=Jornada.objects.select_for_update().filter(
                estado='ABIERTA'
            ).first()
            if not jornada:
                raise ValidationError({
                    'jornada':(
                        'La institucion se encuentra cerrada.'
                        'No es posible solicitar turnos'
                    )
                })
            serializer.save(jornada=jornada)

    # ACCIÓN DEL EMPLEADO: Iniciar atención, completar o cancelar turno
    @action(detail=True, methods=['patch'], url_path='actualizar_estado')
    def actualizar_estado(self, request, pk=None):
        turno = self.get_object()
        if (
            turno.jornada_id is None or
            turno.jornada.estado != 'ABIERTA'
        ):
            return Response(
                {
                    'error': 'No se puede modificar el turno porque su jornada está cerrada.'
                },
                status=status.HTTP_409_CONFLICT
            )
        nuevo_estado = request.data.get('estado')

        transiciones = {'LLAMANDO': ['EN_ATENCION'], 'EN_ATENCION': ['COMPLETADO']}
        if nuevo_estado in transiciones.get(turno.estado, []):
            turno.estado = nuevo_estado
            if nuevo_estado == 'COMPLETADO':
                turno.fecha_atencion = timezone.now()
            turno.save()

            # Si se canceló un turno pendiente, actualizar la posición de los que siguen atrás
            if nuevo_estado == 'CANCELADO':
                self._notificar_avance_cola(turno.servicio_id)

            return Response(TurnoSerializer(turno).data)

        return Response({"error": "Estado inválido"}, status=status.HTTP_400_BAD_REQUEST)

class JornadaViewSet(viewsets.ViewSet):

    def get_permissions(self):
        # Consultar si la jornada está abierta es público.
        if self.action == 'actual':
            return [AllowAny()]

        # Abrir, cerrar y consultar el historial requiere administrador.
        return [IsAuthenticated(), SoloAdmin()]

    # CONSULTAR ESTADO ACTUAL DE LA JORNADA
    @action(detail=False, methods=['get'], url_path='actual')
    def actual(self, request):

        jornada = Jornada.objects.filter(
            estado='ABIERTA'
        ).order_by('-fecha_apertura').first()

        return Response({
            'abierta': jornada is not None,
            'jornada': (
                JornadaSerializer(jornada).data
                if jornada else None
            )
        })

    # ABRIR JORNADA
    @action(detail=False, methods=['post'], url_path='abrir')
    def abrir(self, request):

        try:
            with transaction.atomic():

                jornada_abierta = Jornada.objects.filter(
                    estado='ABIERTA'
                ).exists()

                if jornada_abierta:
                    return Response(
                        {
                            'error': 'Ya existe una jornada abierta.'
                        },
                        status=status.HTTP_409_CONFLICT
                    )

                jornada = Jornada.objects.create(
                    estado='ABIERTA',
                    abierta_por=request.user
                )

        except IntegrityError:
            return Response(
                {
                    'error': 'No se pudo abrir la jornada porque ya existe otra jornada activa.'
                },
                status=status.HTTP_409_CONFLICT
            )

        return Response(
            {
                'mensaje': 'La jornada se abrió correctamente.',
                'jornada': JornadaSerializer(jornada).data
            },
            status=status.HTTP_201_CREATED
        )

    # CERRAR JORNADA
    @action(detail=False, methods=['post'], url_path='cerrar')
    def cerrar(self, request):

        with transaction.atomic():

            jornada = Jornada.objects.select_for_update().filter(
                estado='ABIERTA'
            ).first()

            if not jornada:
                return Response(
                    {
                        'error': 'No existe una jornada abierta para cerrar.'
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            # No cerrar mientras haya ciudadanos sin resolver.
            turnos_pendientes = jornada.turnos.filter(
                estado__in=[
                    'PENDIENTE',
                    'LLAMANDO',
                    'EN_ATENCION'
                ]
            ).count()

            if turnos_pendientes > 0:
                return Response(
                    {
                        'error': (
                            'No se puede cerrar la jornada mientras existan '
                            'turnos pendientes, llamados o en atención.'
                        ),
                        'turnos_sin_resolver': turnos_pendientes
                    },
                    status=status.HTTP_409_CONFLICT
                )

            jornada.estado = 'CERRADA'
            jornada.fecha_cierre = timezone.now()
            jornada.cerrada_por = request.user

            jornada.save(
                update_fields=[
                    'estado',
                    'fecha_cierre',
                    'cerrada_por'
                ]
            )

        return Response(
            {
                'mensaje': 'La jornada se cerró correctamente.',
                'jornada': JornadaSerializer(jornada).data
            },
            status=status.HTTP_200_OK
        )

    # CONSULTAR HISTORIAL DE JORNADAS
    @action(detail=False, methods=['get'], url_path='historial')
    def historial(self, request):

        jornadas = Jornada.objects.all().order_by(
            '-fecha_apertura'
        )

        return Response(
            JornadaSerializer(jornadas, many=True).data
        )