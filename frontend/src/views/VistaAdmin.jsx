import React, { useCallback, useEffect, useState } from 'react';
import { Loading, Spinner } from '../components/Loading';

const API_URL = `http://${window.location.hostname}:8000/api`;
const servicioVacio = { nombre: '', codigo: '', descripcion: '', activo: true };

export default function VistaAdmin() {
  const [turnos, setTurnos] = useState([]);
  const [servicios, setServicios] = useState([]);
  const [filtros, setFiltros] = useState({ fecha: '', servicio: '', estado: '' });
  const [servicioForm, setServicioForm] = useState(servicioVacio);
  const [editando, setEditando] = useState(null);
  const [mensaje, setMensaje] = useState('');
  const [cargandoTurnos, setCargandoTurnos] = useState(true);
  const [cargandoServicios, setCargandoServicios] = useState(true);
  const [accionCargando, setAccionCargando] = useState('');
  const [estadoJornada, setEstadoJornada]=useState({abierta:false, jornada: null});
  const [cargandoJornada, setCargandoJornada]=useState(true);
  const [mensajeJornada, setMensajeJornada]=useState('');
  const token = localStorage.getItem('token');

  const cargarTurnos = useCallback(async () => {
    setCargandoTurnos(true);
    try {
    const params = new URLSearchParams(Object.entries(filtros).filter(([, v]) => v));
    const res = await fetch(`${API_URL}/turnos/?${params}`, { headers: { Authorization: `Token ${token}` } });
    if (res.status === 401) { localStorage.removeItem('token'); window.location.href = '/login'; return; }
    const data = await res.json();
    setTurnos(data.results || data);
    } catch (error) {
      setMensaje('No se pudieron cargar los turnos. Intenta actualizar la lista.');
    } finally {
      setCargandoTurnos(false);
    }
  }, [filtros, token]);

  const cargarServicios = useCallback(async () => {
    setCargandoServicios(true);
    try {
    const res = await fetch(`${API_URL}/servicios/`, { headers: { Authorization: `Token ${token}` } });
    const data = await res.json();
    setServicios(data.results || data);
    } catch (error) {
      setMensaje('No se pudieron cargar los servicios.');
    } finally {
      setCargandoServicios(false);
    }
  }, [token]);

  const cargarJornada = useCallback(async () => {
    setCargandoJornada(true);
      try {
        const res = await fetch(`${API_URL}/jornadas/actual/`, {
          headers: {
            Authorization: `Token ${token}`
          }
        });

        const data = await res.json();

        if (!res.ok) {
          throw new Error(data.error || 'No se pudo consultar la jornada.');
        }

        setEstadoJornada(data);

      } catch (error) {
          setMensajeJornada(error.message);
      } finally {
          setCargandoJornada(false);
      }
}, [token]);

  useEffect(() => { cargarTurnos(); cargarServicios(); cargarJornada(); }, [cargarTurnos, cargarServicios, cargarJornada]);

  
  const gestionarJornada = async (accion) => {
    if (
      accion === 'cerrar' &&
      !window.confirm(
        '¿Estás seguro de que deseas cerrar la jornada?'
      )
    ) {
      return;
    }

    setAccionCargando(`jornada-${accion}`);
    setMensajeJornada('');

    try {

      // Construir correctamente la dirección del backend
      const url = API_URL + '/jornadas/' + accion + '/';

      console.log('URL de la petición:', url);

      const res = await fetch(url, {
        method: 'POST',
        headers: {
          Authorization: `Token ${token}`,
          'Content-Type': 'application/json'
        }
      });

      const data = await res.json().catch(() => ({}));

      if (!res.ok) {
        setMensajeJornada(
          data.error || 'No se pudo realizar la operación.'
        );
        return;
      }

      setMensajeJornada(data.mensaje);

      await cargarJornada();
      await cargarTurnos();

    } catch (error) {

      console.error('Error al gestionar jornada:', error);

      setMensajeJornada(
        'No se pudo comunicar con el servidor.'
      );

    } finally {
      setAccionCargando('');
    }
};


  const guardarServicio = async (e) => {
    e.preventDefault(); setMensaje('');
    setAccionCargando('guardar');
    try {
    const url = editando ? `${API_URL}/servicios/${editando}/` : `${API_URL}/servicios/`;
    const res = await fetch(url, { method: editando ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Token ${token}` }, body: JSON.stringify(servicioForm) });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) { setMensaje(Object.values(data).flat().join(' ' ) || 'No se pudo guardar el servicio.'); return; }
    setServicioForm(servicioVacio); setEditando(null); setMensaje('Servicio guardado.'); cargarServicios();
    } catch (error) {
      setMensaje('No se pudo guardar el servicio. Intenta nuevamente.');
    } finally {
      setAccionCargando('');
    }
  };

  const eliminarServicio = async (servicio) => {
    if (!window.confirm(`¿Eliminar el servicio “${servicio.nombre}”?`)) return;
    setAccionCargando(`eliminar-${servicio.id}`);
    try {
    const res = await fetch(`${API_URL}/servicios/${servicio.id}/`, { method: 'DELETE', headers: { Authorization: `Token ${token}` } });
    if (!res.ok) { const data = await res.json().catch(() => ({})); setMensaje(data.error || 'No se pudo eliminar: revise si tiene turnos pendientes.'); return; }
    setMensaje('Servicio eliminado.'); cargarServicios();
    } catch (error) {
      setMensaje('No se pudo eliminar el servicio. Intenta nuevamente.');
    } finally {
      setAccionCargando('');
    }
  };

  const atender = async (turno) => {
    setAccionCargando(`atender-${turno.id}`);
    try {
    const res = await fetch(`${API_URL}/turnos/${turno.id}/atender/`, { method: 'PATCH', headers: { Authorization: `Token ${token}` } });
    if (res.ok) cargarTurnos(); else { const data = await res.json().catch(() => ({})); setMensaje(data.error || 'No se pudo atender el turno.'); }
    } catch (error) {
      setMensaje('No se pudo atender el turno. Intenta nuevamente.');
    } finally {
      setAccionCargando('');
    }
  };

  const getBadgeColor = (estado) => ({ PENDIENTE: 'ql-badge-pendiente', LLAMANDO: 'ql-badge-llamando', EN_ATENCION: 'ql-badge-atencion', COMPLETADO: 'ql-badge-completado', CANCELADO: 'ql-badge-cancelado' }[estado] || 'ql-badge-default');
  const pendientes = turnos.filter((t) => t.estado === 'PENDIENTE').length;
  const activos = turnos.filter((t) => ['LLAMANDO', 'EN_ATENCION'].includes(t.estado)).length;
  const completados = turnos.filter((t) => t.estado === 'COMPLETADO').length;

  return <>
    <div className="ql-card" style={{ marginBottom: 20 }}>

    <div className="ql-page-header">
      <div>
        <h2 className="ql-page-title">
          Control de Jornada
        </h2>

        <p className="ql-page-subtitle">
          Administra los periodos de atención de la institución.
        </p>
      </div>

      <span className={`ql-badge ${
        estadoJornada.abierta
          ? 'ql-badge-completado'
          : 'ql-badge-cancelado'
      }`}>
        {cargandoJornada
          ? 'Consultando...'
          : estadoJornada.abierta
            ? 'Jornada Abierta'
            : 'Jornada Cerrada'}
      </span>
    </div>

    {mensajeJornada && (
      <div className="ql-alert">
        {mensajeJornada}
      </div>
    )}

    {estadoJornada.jornada && (
      <div style={{ marginBottom: 20 }}>
        <p>
          <strong>Fecha de apertura:</strong>{' '}
          {new Date(
            estadoJornada.jornada.fecha_apertura
          ).toLocaleString('es-EC')}
        </p>

        {estadoJornada.jornada.fecha_cierre && (
          <p>
            <strong>Fecha de cierre:</strong>{' '}
            {new Date(
              estadoJornada.jornada.fecha_cierre
            ).toLocaleString('es-EC')}
          </p>
        )}

        <p>
          <strong>Administrador responsable:</strong>{' '}
          {estadoJornada.jornada.abierta_por || 'No registrado'}
        </p>
      </div>
    )}

    <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>

      {!estadoJornada.abierta ? (

        <button
          className="ql-btn ql-btn-success"
          onClick={() => gestionarJornada('abrir')}
          disabled={cargandoJornada || Boolean(accionCargando)}
        >
          {accionCargando === 'jornada-abrir'
            ? 'Abriendo jornada...'
            : 'Abrir Jornada'}
        </button>

      ) : (

        <button
          className="ql-btn ql-btn-danger"
          onClick={() => gestionarJornada('cerrar')}
          disabled={cargandoJornada || Boolean(accionCargando)}
        >
          {accionCargando === 'jornada-cerrar'
            ? 'Cerrando jornada...'
            : 'Cerrar Jornada'}
        </button>

      )}

      <button
        className="ql-btn ql-btn-outline"
        onClick={cargarJornada}
        disabled={cargandoJornada || Boolean(accionCargando)}
      >
        Actualizar Estado
      </button>

    </div>

  </div>
  </>;
}
