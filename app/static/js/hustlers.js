document.addEventListener("DOMContentLoaded", () => {
  const track = document.getElementById("swipeTrack");
  const handle = document.getElementById("swipeHandle");
  const fill = document.getElementById("swipeFill");
  const label = document.getElementById("swipeLabel");
  const hiddenConfirmed = document.getElementById("safetyConfirmedInput");
  const requestFormFields = document.getElementById("requestFormFields");
  const a11yBtn = document.getElementById("a11yConfirmBtn");

  if (!track || !handle || !hiddenConfirmed || !requestFormFields) return;

  let dragging = false;
  let confirmed = false;

  const setProgress = (pct) => {
    const clamped = Math.max(0, Math.min(100, Math.round(pct)));
    const maxTravel = Math.max(1, track.clientWidth - handle.offsetWidth - 8);
    handle.style.transform = `translateX(${(maxTravel * clamped) / 100}px)`;
    if (fill) fill.style.width = `${clamped}%`;
    track.setAttribute("aria-valuenow", String(clamped));

    if (clamped >= 94 && !confirmed) {
      confirmed = true;
      dragging = false;
      track.classList.add("confirmed");
      hiddenConfirmed.value = "true";
      requestFormFields.classList.remove("d-none");
      if (label) label.textContent = "Leitura confirmada — pode enviar o pedido";
      handle.innerHTML = "✓";
      if (a11yBtn) a11yBtn.classList.add("d-none");
    }
  };

  const updateFromX = (clientX) => {
    if (confirmed) return;
    const rect = track.getBoundingClientRect();
    const maxTravel = Math.max(1, rect.width - handle.offsetWidth - 8);
    const raw = clientX - rect.left - handle.offsetWidth / 2 - 4;
    setProgress((raw / maxTravel) * 100);
  };

  handle.addEventListener("pointerdown", (e) => {
    if (confirmed) return;
    dragging = true;
    handle.setPointerCapture(e.pointerId);
    updateFromX(e.clientX);
  });

  track.addEventListener("pointermove", (e) => {
    if (dragging && !confirmed) updateFromX(e.clientX);
  });

  const endDrag = () => {
    if (!confirmed) {
      dragging = false;
      setProgress(0);
    }
  };

  track.addEventListener("pointerup", endDrag);
  track.addEventListener("pointercancel", endDrag);

  track.addEventListener("keydown", (e) => {
    if (confirmed) return;
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const curr = Number(track.getAttribute("aria-valuenow") || "0");
      setProgress(curr + 25);
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      setProgress(100);
    }
  });

  if (a11yBtn) {
    a11yBtn.addEventListener("click", () => setProgress(100));
  }
});
