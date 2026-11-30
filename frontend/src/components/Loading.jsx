import React from 'react';

export function Spinner({ label = 'Cargando...', large = false, soft = false }) {
  return <span className={`ql-loading-inline${soft ? ' ql-loading-soft' : ''}`} role="status" aria-live="polite"><span className={`ql-spinner${large ? ' ql-spinner-lg' : ''}`} aria-hidden="true" /><span>{label}</span></span>;
}

export function Loading({ label = 'Cargando...', large = false }) {
  return <div className="ql-loading" role="status" aria-live="polite"><Spinner label={label} large={large} /></div>;
}
