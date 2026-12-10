/* Keep Leaflet's viewport and imagery in sync in mobile/in-app browsers. */
window.attachRecordMapRecovery = (map, tiles, container, status, reload) => {
  let frame = null, retry = null, failed = false, retries = 0, redraw = false;
  let width=0, height=0;
  const schedule = (reloadTiles = false) => {
    redraw = redraw || reloadTiles;
    if (frame !== null) return;
    frame = requestAnimationFrame(() => {
      frame = null;
      if (!container.clientWidth || !container.clientHeight) return;
      // ResizeObserver catches layout changes that do not resize the window.
      // Keep the geographic center fixed; do not animate the pane translation.
      if(width!==container.clientWidth || height!==container.clientHeight || redraw){
        width=container.clientWidth;height=container.clientHeight;
        map.invalidateSize({animate: false, pan: true, debounceMoveend: true});
      }
      if (redraw) { redraw = false; tiles.redraw(); }
    });
  };
  const recover = () => {
    clearTimeout(retry); retry = null; retries = 0;
    map.stop(); schedule(true);
  };
  const onLoading = () => { failed = false; };
  const onError = () => {
    failed = true; if(reload)reload.hidden=false;
    status.textContent = reload ? 'Some satellite tiles could not load. Reload the map to retry; the site dropdown still works.' : 'Some satellite tiles could not load. You can still enter coordinates manually.';
    // One automatic retry per failed loading cycle, never an endless request loop.
    if (retries < 1 && retry === null) {
      retries++;
      retry = setTimeout(() => { retry = null; schedule(true); }, 1500);
    }
  };
  const onLoad = () => {
    if (!failed) {
      clearTimeout(retry); retry = null; retries = 0;
      status.textContent = ''; if(reload)reload.hidden=true;
    }
  };
  const onResize = () => schedule();
  const onPageShow = event => schedule(event.persisted);
  const onVisible = () => { if (document.visibilityState === 'visible') schedule(true); };
  const observer = window.ResizeObserver ? new ResizeObserver(onResize) : null;
  observer?.observe(container);
  window.addEventListener('resize', onResize);
  window.visualViewport?.addEventListener('resize', onResize);
  window.addEventListener('pageshow', onPageShow);
  window.addEventListener('online', recover);
  document.addEventListener('visibilitychange', onVisible);
  reload?.addEventListener('click', recover);
  tiles.on('loading', onLoading).on('tileerror', onError).on('load', onLoad);
  map.on('unload', () => {
    if (frame !== null) cancelAnimationFrame(frame);
    clearTimeout(retry); observer?.disconnect();
    window.removeEventListener('resize', onResize);
    window.visualViewport?.removeEventListener('resize', onResize);
    window.removeEventListener('pageshow', onPageShow);
    window.removeEventListener('online', recover);
    document.removeEventListener('visibilitychange', onVisible);
    reload?.removeEventListener('click', recover);
    tiles.off('loading', onLoading).off('tileerror', onError).off('load', onLoad);
  });
  schedule();
};
