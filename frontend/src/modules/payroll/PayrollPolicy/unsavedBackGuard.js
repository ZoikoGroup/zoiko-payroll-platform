// Browser Back guard for BrowserRouter (which has no route blocker). While installed, one guard entry is pushed on top of the current page;
// pressing Back pops it and asks first. Cancel -> the current entry is pushed again, so the user stays and Back keeps warning.
// OK -> the guard is removed and history goes back once more, i.e. to the page before this one.
export function installBackGuard(win, confirmLeave) {
  win.history.pushState({ unsavedGuard: true }, "", win.location.href);
  let active = true;
  const onPop = () => {
    if (!active) return;
    if (confirmLeave()) {
      active = false;
      win.removeEventListener("popstate", onPop);
      win.history.back();
    } else {
      win.history.pushState({ unsavedGuard: true }, "", win.location.href);
    }
  };
  win.addEventListener("popstate", onPop);
  return () => { active = false; win.removeEventListener("popstate", onPop); };
}
