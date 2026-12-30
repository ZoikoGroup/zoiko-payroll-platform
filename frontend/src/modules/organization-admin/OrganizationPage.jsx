import { useState, useEffect, useRef } from "react";
import { useSearchParams } from "react-router-dom";
import {
  getOrganizationDetails,
  updateOrganizationDetails,
  getOrganizationDashboardStats,
  getOrganizationActivity,
  uploadOrganizationLogo,
} from "../../service/orgAdminService";
import { useOrganization } from "../../context/OrganizationContext";
import { X, CheckCircle, AlertTriangle, RefreshCw, Upload, Lock } from "lucide-react";
import { getRegistrationTaxFields, getJurisdictionCode, getJurisdictionTaxFields, isJurisdictionTaxValueValid } from "../../utils/jurisdictionTax";
import { getCurrencyForJurisdiction, getCurrencyInfo } from "../../utils/currency";
import { orgProfileForm, orgProfileChanges, orgProfileErrors, orgSaveErrorMessage, ORG_NAME_MAX } from "../../utils/orgProfileEdit";

const styles = `
  @import url('https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,400;0,9..144,500;0,9..144,600;0,9..144,700;1,9..144,500&family=Inter:wght@400;500;600;700;800&family=IBM+Plex+Mono:wght@400;500&display=swap');

  .org-dash{
    --bg:#F7F5F1;
    --glass: rgba(255,255,255,0.72);
    --glass-solid:#FFFFFF;
    --glass-border: rgba(28,24,40,0.08);
    --ink:#1C1826;
    --ink-soft:#635C72;
    --ink-faint:#9D96AB;
    --accent:#087CC1;
    --accent-deep:#0B3554;
    --accent-soft: rgba(8,124,193,0.10);
    --amber:#D9791E;
    --amber-deep:#B8600F;
    --amber-soft: rgba(217,121,30,0.12);
    --success:#178A50;
    --success-soft:rgba(23,138,80,0.11);
    --danger:#D6304C;
    --danger-soft:rgba(214,48,76,0.10);
    --muted:#635C72;
    --muted-soft:rgba(28,24,40,0.07);
    --muted-border:rgba(28,24,40,0.16);
    --radius:18px;

    position:relative;
    background:var(--bg);
    color:var(--ink);
    font-family:'Inter', sans-serif;
    -webkit-font-smoothing:antialiased;
    min-height:100vh;
    overflow-x:clip;
    isolation:isolate;
  }
  .org-dash *{ box-sizing:border-box; }

  /* Dark theme — reuses the same neutral palette already used across the rest
     of the app (Compliance/Payroll dark: classes) so there's one consistent
     dark theme, not a second one invented just for this page. Overriding the
     tokens here is enough because every rule below reads colors from them. */
  .dark .org-dash{
    --bg:#1A1816;
    --glass: rgba(34,29,26,0.72);
    --glass-solid:#221D1A;
    --glass-border:#38312D;
    --ink:#F0EDE8;
    --ink-soft:#A69B93;
    --ink-faint:#756B64;
    --muted:#A69B93;
    --muted-soft:rgba(240,237,232,0.08);
    --muted-border:rgba(240,237,232,0.14);
  }
  .dark .org-dash .btn-ghost:hover{ background:var(--glass-solid); }
  .dark .org-dash .banner-text{ color:#FFB4C0; }
  .dark .org-dash .locked-section{ background:rgba(255,255,255,0.03); }
  .dark .org-dash .save-error{ color:#FCA5A5; background:rgba(248,113,113,0.10); border-color:rgba(248,113,113,0.30); }
  .dark .org-dash .modal-foot{ background:rgba(255,255,255,0.025); }
  .dark .org-dash .glass{
    box-shadow:0 1px 0 rgba(255,255,255,0.05) inset, 0 20px 40px -26px rgba(0,0,0,0.4);
  }
  .dark .org-dash .glass:hover{
    box-shadow:0 1px 0 rgba(255,255,255,0.05) inset, 0 24px 44px -24px rgba(0,0,0,0.5);
  }

  .org-dash .orb{ position:absolute; border-radius:50%; filter:blur(100px); z-index:0; pointer-events:none; }
  .org-dash .orb-1{ width:560px; height:560px; top:-220px; right:-160px; background:radial-gradient(circle, rgba(8,124,193,0.16), transparent 70%); }
  .org-dash .orb-2{ width:480px; height:480px; bottom:-200px; left:-160px; background:radial-gradient(circle, rgba(217,121,30,0.14), transparent 70%); }
  .org-dash .grain{
    position:absolute; inset:0; z-index:1; pointer-events:none; opacity:0.035; mix-blend-mode:multiply;
    background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='120' height='120'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.85' numOctaves='2' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E");
  }

  .org-dash .page{ position:relative; z-index:2; max-width:1180px; margin:0 auto; padding:44px 32px 90px; }

  @keyframes org-rise{ from{ opacity:0; transform:translateY(14px);} to{ opacity:1; transform:translateY(0);} }
  .org-dash .rise{ animation:org-rise .6s cubic-bezier(.2,.7,.3,1) both; }
  @media (prefers-reduced-motion: reduce){ .org-dash .rise{ animation:none; } }

  .org-dash .hero{
    display:flex; align-items:center; justify-content:space-between; gap:24px;
    margin-bottom:22px; flex-wrap:wrap;
  }
  .org-dash h1.title{
    font-family:'Fraunces', serif; font-weight:600; font-size:52px; line-height:1.2;
    margin:0 0 12px; letter-spacing:-0.015em;
    background:linear-gradient(100deg, var(--ink) 25%, var(--amber-deep) 62%, var(--accent-deep) 100%);
    -webkit-background-clip:text; background-clip:text; color:transparent;
  }
  @media (max-width:640px){ .org-dash h1.title{ font-size:38px; } }
  .org-dash .subtitle{ color:var(--ink-soft); font-size:15px; margin:0; max-width:520px; }
  .org-dash .head-actions{ display:flex; flex-wrap:wrap; gap:10px; flex:none; }
  @media (max-width:640px){ .org-dash .head-actions{ flex:1 1 100%; } }

  .org-dash .btn{
    font-family:'Inter', sans-serif; font-size:13.5px; font-weight:600;
    padding:12px 20px; border-radius:11px; cursor:pointer;
    display:inline-flex; align-items:center; gap:8px; border:1px solid transparent;
    transition:transform .18s ease, box-shadow .18s ease, background .18s ease, border-color .18s ease;
    white-space:nowrap;
  }
  .org-dash .btn:hover{ transform:translateY(-2px); }
  .org-dash .btn-primary{
    background:linear-gradient(120deg, var(--amber), var(--accent));
    color:#fff; box-shadow:0 10px 26px -10px rgba(8,124,193,0.5);
  }
  .org-dash .btn-primary:hover{ box-shadow:0 14px 32px -10px rgba(8,124,193,0.65); }
  .org-dash .btn-ghost{ background:var(--glass-solid); color:var(--ink); border-color:var(--glass-border); box-shadow:0 1px 2px rgba(28,24,40,0.04); }
  .org-dash .btn-ghost:hover{ border-color:rgba(28,24,40,0.18); background:#fff; }
  .org-dash .btn[disabled]{ opacity:0.5; cursor:not-allowed; transform:none; }

  .org-dash .glass{
    background:var(--glass); border:1px solid var(--glass-border); border-radius:var(--radius);
    backdrop-filter:blur(18px); -webkit-backdrop-filter:blur(18px);
    box-shadow:0 1px 0 rgba(255,255,255,0.6) inset, 0 20px 40px -26px rgba(28,24,40,0.16);
    transition:border-color .2s ease, transform .2s ease, box-shadow .2s ease;
  }
  .org-dash .glass:hover{ border-color:rgba(28,24,40,0.14); box-shadow:0 1px 0 rgba(255,255,255,0.6) inset, 0 24px 44px -24px rgba(28,24,40,0.2); }

  .org-dash .id-card{
    padding:26px 30px; display:flex; align-items:center; justify-content:space-between;
    gap:24px; margin:30px 0 20px; flex-wrap:wrap; position:relative; overflow:hidden;
  }
  .org-dash .id-left{ display:flex; align-items:center; gap:18px; }
  .org-dash .org-mark{
    width:60px; height:60px; border-radius:16px; flex:none; position:relative;
    background:linear-gradient(155deg, var(--amber), var(--accent-deep));
    display:flex; align-items:center; justify-content:center;
    box-shadow:0 0 0 1px rgba(255,255,255,0.4) inset, 0 12px 28px -10px rgba(217,121,30,0.45);
  }
  .org-dash .org-mark svg{ width:27px; height:27px; }
  .org-dash .org-name{ font-family:'Fraunces', serif; font-weight:600; font-size:23px; margin:0 0 8px; color:var(--ink); }
  .org-dash .org-meta{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; font-size:13px; color:var(--ink-soft); }
  .org-dash .code-tag{
    font-family:'IBM Plex Mono', monospace; font-size:11.5px; letter-spacing:0.03em;
    background:var(--accent-soft); color:var(--accent-deep); border:1px solid rgba(8,124,193,0.22);
    padding:3px 9px; border-radius:6px;
  }
  .org-dash .status-pill{
    display:inline-flex; align-items:center; gap:6px; font-size:12.5px; font-weight:600;
    padding:3px 10px 3px 8px; border-radius:100px; background:var(--success-soft); color:var(--success);
    border:1px solid rgba(23,138,80,0.22);
  }
  .org-dash .status-pill .dot{ width:6px; height:6px; border-radius:100px; background:currentColor; box-shadow:0 0 6px currentColor; }
  .org-dash .dim{ color:var(--ink-faint); }

  .org-dash .banner{
    display:flex; align-items:flex-start; gap:14px; padding:17px 20px; margin-bottom:32px;
    border-radius:14px; background:var(--danger-soft); border:1px solid rgba(214,48,76,0.25);
  }
  .org-dash .banner-icon{
    width:30px; height:30px; border-radius:9px; background:rgba(214,48,76,0.12);
    border:1px solid rgba(214,48,76,0.3); display:flex; align-items:center; justify-content:center;
    flex:none; color:var(--danger); font-weight:700; font-size:15px;
  }
  .org-dash .banner-text{ font-size:13.5px; line-height:1.6; color:#7A1B2C; flex:1; }
  .org-dash .banner-text b{ color:var(--danger); }

  .org-dash .stat-strip{ display:grid; grid-template-columns:repeat(4, 1fr); gap:16px; margin-bottom:20px; }
  @media (max-width:860px){ .org-dash .stat-strip{ grid-template-columns:repeat(2, 1fr); } }
  .org-dash .stat-tile{ padding:22px 22px 20px; position:relative; overflow:hidden; }
  .org-dash .stat-tile .glow{
    position:absolute; width:120px; height:120px; border-radius:50%; filter:blur(44px);
    top:-40px; right:-30px; opacity:0.28; pointer-events:none;
  }
  .org-dash .stat-label{ font-size:11.5px; letter-spacing:0.06em; text-transform:uppercase; color:var(--ink-faint); margin:0 0 12px; }
  .org-dash .stat-value{ font-family:'Fraunces', serif; font-size:32px; font-weight:600; margin:0; line-height:1; color:var(--ink); }
  .org-dash .stat-sub{ font-size:12px; color:var(--ink-faint); margin-top:8px; }

  .org-dash .grid{ display:grid; grid-template-columns:1fr 1fr; gap:16px; margin-bottom:16px; }
  @media (max-width:860px){ .org-dash .grid{ grid-template-columns:1fr; } }

  .org-dash .panel-head{
    display:flex; align-items:center; gap:12px; padding:20px 24px; border-bottom:1px solid var(--glass-border);
  }
  .org-dash .panel-icon{
    width:34px; height:34px; border-radius:10px; flex:none;
    display:flex; align-items:center; justify-content:center;
  }
  .org-dash .icon-violet{ background:var(--accent-soft); color:var(--accent-deep); border:1px solid rgba(8,124,193,0.2); }
  .org-dash .icon-amber{ background:var(--amber-soft); color:var(--amber-deep); border:1px solid rgba(217,121,30,0.22); }
  .org-dash .panel-title{ font-size:14.5px; font-weight:600; margin:0 0 2px; color:var(--ink); }
  .org-dash .panel-sub{ font-size:12px; color:var(--ink-faint); margin:0; }

  .org-dash .rows{ padding:6px 24px 18px; }
  .org-dash .row{
    display:flex; align-items:center; justify-content:space-between;
    padding:13px 0; border-bottom:1px solid rgba(28,24,40,0.055);
    font-size:13.5px;
  }
  .org-dash .row:last-child{ border-bottom:none; }
  .org-dash .row .label{ color:var(--ink-soft); }
  .org-dash .row .value{ font-weight:600; color:var(--ink); text-align:right; }
  .org-dash .row .value.mono{ font-family:'IBM Plex Mono', monospace; font-weight:500; font-size:13px; }
  .org-dash .row .value.faint{ color:var(--ink-faint); font-weight:500; }

  .org-dash .workforce-body{ padding:26px 24px 30px; display:flex; align-items:center; gap:40px; flex-wrap:wrap; }
  .org-dash .ring-wrap{ position:relative; width:190px; height:190px; flex:none; }
  .org-dash .ring-center{ position:absolute; inset:0; display:flex; flex-direction:column; align-items:center; justify-content:center; }
  .org-dash .ring-center .num{ font-family:'Fraunces', serif; font-size:38px; font-weight:600; line-height:1; color:var(--ink); }
  .org-dash .ring-center .lbl{ font-size:11px; letter-spacing:0.08em; text-transform:uppercase; color:var(--ink-faint); margin-top:4px; }

  .org-dash .legend{ flex:1; min-width:230px; }
  .org-dash .legend-row{
    display:flex; align-items:center; justify-content:space-between; padding:11px 0;
    border-bottom:1px solid rgba(28,24,40,0.055); font-size:13.5px;
  }
  .org-dash .legend-row:last-of-type{ border-bottom:none; }
  .org-dash .legend-left{ display:flex; align-items:center; gap:10px; color:var(--ink-soft); }
  .org-dash .swatch{ width:9px; height:9px; border-radius:3px; }
  .org-dash .legend-figs{ display:flex; align-items:center; gap:10px; }
  .org-dash .legend-figs .count{ font-weight:600; font-family:'IBM Plex Mono', monospace; font-size:13px; color:var(--ink); }
  .org-dash .legend-figs .pct{ color:var(--ink-faint); font-size:12px; width:34px; text-align:right; }

  .org-dash .foot-note{
    margin-top:16px; padding-top:16px; border-top:1px dashed var(--glass-border);
    font-size:12.5px; color:var(--ink-soft); display:flex; gap:20px; flex-wrap:wrap;
  }
  .org-dash .foot-note b{ color:var(--ink); }

  .org-dash .section-label{
    font-size:11.5px; font-weight:700; letter-spacing:0.1em; text-transform:uppercase;
    color:var(--ink-faint); margin:38px 0 14px;
  }

  .org-dash .dept-list{ padding:18px 24px 24px; display:flex; flex-direction:column; gap:14px; }
  .org-dash .dept-row{ display:flex; align-items:center; gap:12px; }
  .org-dash .dept-name{ width:140px; flex:none; font-size:13px; font-weight:600; color:var(--ink); }
  .org-dash .dept-track{ flex:1; height:8px; border-radius:100px; background:rgba(28,24,40,0.07); overflow:hidden; }
  .org-dash .dept-fill{ height:100%; border-radius:100px; background:linear-gradient(90deg,var(--accent),var(--accent-deep)); }
  .org-dash .dept-count{ width:28px; flex:none; text-align:right; font-size:13px; font-weight:700; color:var(--ink); }

  .org-dash .simple-table{ width:100%; border-collapse:collapse; font-size:13px; }
  .org-dash .simple-table th{
    text-align:left; font-size:10.5px; font-weight:700; letter-spacing:0.06em; text-transform:uppercase;
    color:var(--ink-faint); padding:12px 24px; border-bottom:1px solid var(--glass-border);
  }
  .org-dash .simple-table td{ padding:13px 24px; border-bottom:1px solid rgba(28,24,40,0.055); color:var(--ink); }
  .org-dash .simple-table tr:last-child td{ border-bottom:none; }
  .org-dash .emp-cell{ display:flex; align-items:center; gap:10px; }
  .org-dash .emp-avatar{
    width:28px; height:28px; border-radius:8px; flex:none; display:flex; align-items:center; justify-content:center;
    font-size:11px; font-weight:700; color:#fff; background:linear-gradient(135deg,var(--accent),var(--accent-deep));
  }
  .org-dash .status-dot{ display:inline-flex; align-items:center; gap:6px; }
  .org-dash .status-dot .dot{ width:7px; height:7px; border-radius:50%; flex:none; }
  .org-dash .empty-cell{ padding:30px 24px; text-align:center; color:var(--ink-faint); font-size:13px; }

  .org-dash .activity-list{ padding:6px 24px 18px; }
  .org-dash .activity-row{
    display:flex; align-items:flex-start; gap:12px; padding:13px 0; border-bottom:1px solid rgba(28,24,40,0.055);
  }
  .org-dash .activity-row:last-child{ border-bottom:none; }
  .org-dash .activity-dot{ width:8px; height:8px; border-radius:50%; margin-top:5px; flex:none; }
  .org-dash .activity-desc{ font-size:13.5px; color:var(--ink); line-height:1.5; }
  .org-dash .activity-time{ font-size:11.5px; color:var(--ink-faint); margin-top:2px; }

  .org-dash .modal-overlay{
    position:fixed; inset:0; z-index:60; display:flex; align-items:center; justify-content:center;
    background:rgba(28,24,40,0.45); backdrop-filter:blur(6px); -webkit-backdrop-filter:blur(6px); padding:16px;
  }
  .org-dash .modal{
    width:100%; max-width:560px; max-height:88vh; display:flex; flex-direction:column; overflow:hidden;
  }
  .org-dash .modal.modal-edit-org{ max-width:760px; max-height:90vh; }
  .org-dash .modal-head{
    display:flex; align-items:flex-start; justify-content:space-between; gap:12px;
    padding:22px 26px 18px; border-bottom:1px solid var(--glass-border);
  }
  .org-dash .modal-title{ font-family:'Fraunces', serif; font-weight:600; font-size:20px; margin:0 0 3px; color:var(--ink); }
  .org-dash .modal-sub{ font-size:12px; color:var(--ink-faint); margin:0; }
  .org-dash .modal-close{
    width:32px; height:32px; border-radius:10px; border:1px solid var(--glass-border);
    background:var(--glass-solid); color:var(--ink-soft); cursor:pointer; flex:none;
    display:flex; align-items:center; justify-content:center;
  }
  .org-dash .modal-close:hover{ color:var(--ink); border-color:rgba(28,24,40,0.18); }
  .org-dash .modal-body{ padding:20px 26px; overflow-y:auto; display:flex; flex-direction:column; gap:16px; flex:1 1 auto; min-height:0; }
  .org-dash .modal-edit-org .modal-body{ gap:22px; }
  .org-dash .form-section{ display:flex; flex-direction:column; gap:12px; }
  .org-dash .form-section + .form-section{ padding-top:18px; border-top:1px solid var(--glass-border); }
  .org-dash .form-section-title{
    display:flex; align-items:center; gap:6px; margin:0; font-size:12px; font-weight:700;
    text-transform:uppercase; letter-spacing:0.06em; color:var(--ink-soft);
  }
  .org-dash .form-field .req{ color:var(--danger, #dc2626); }
  .org-dash .field-hint{ font-size:11.5px; color:var(--ink-faint); margin:5px 0 0; line-height:1.45; }
  .org-dash .field-error{ font-size:11.5px; color:var(--danger, #dc2626); margin:5px 0 0; }
  .org-dash .form-field .has-error{ border-color:var(--danger, #dc2626); }
  .org-dash .locked-section{
    background:rgba(28,24,40,0.03); border:1px dashed var(--glass-border); border-radius:14px; padding:16px;
  }
  .org-dash .form-section + .locked-section{ border-top:1px dashed var(--glass-border); padding-top:16px; }
  .org-dash .locked-note{ font-size:12px; color:var(--ink-soft); margin:0; line-height:1.5; }
  .org-dash .locked-label{
    display:flex; align-items:center; gap:5px; font-size:11.5px; font-weight:600; color:var(--ink-soft);
    margin-bottom:6px; letter-spacing:0.02em;
  }
  .org-dash .locked-value{
    min-height:40px; display:flex; align-items:center; padding:0 12px; border-radius:11px; font-size:13.5px;
    color:var(--ink); background:transparent; border:1px solid var(--glass-border); cursor:default; user-select:text;
  }
  .org-dash .locked-value.is-empty{ color:var(--ink-faint); font-style:italic; }
  .org-dash .save-error{
    display:flex; align-items:flex-start; gap:8px; margin:0 26px 12px; padding:10px 12px; border-radius:10px;
    font-size:12.5px; color:var(--danger, #b91c1c); background:rgba(220,38,38,0.08); border:1px solid rgba(220,38,38,0.25);
  }
  .org-dash .foot-note{ margin-right:auto; align-self:center; font-size:12px; color:var(--ink-faint); }
  .org-dash .modal-foot .btn:disabled{ opacity:0.55; cursor:not-allowed; }
  .org-dash .logo-picker{ display:flex; align-items:center; gap:16px; }
  .org-dash .logo-preview{
    width:64px; height:64px; border-radius:14px; flex:none; overflow:hidden;
    background:linear-gradient(155deg, var(--amber), var(--accent-deep));
    display:flex; align-items:center; justify-content:center; color:#fff;
  }
  .org-dash .logo-preview img{ width:100%; height:100%; object-fit:contain; }
  .org-dash .form-grid{ display:grid; grid-template-columns:1fr 1fr; gap:14px; }
  .org-dash .form-grid.form-grid-3{ grid-template-columns:repeat(3, 1fr); }
  @media (max-width:767px){
    .org-dash .modal-edit-org .form-grid, .org-dash .modal-edit-org .form-grid.form-grid-3{ grid-template-columns:1fr; }
    .org-dash .modal.modal-edit-org{ max-height:94vh; }
    .org-dash .modal-edit-org .modal-head, .org-dash .modal-edit-org .modal-body, .org-dash .modal-edit-org .modal-foot{ padding-left:16px; padding-right:16px; }
    .org-dash .modal-edit-org .save-error{ margin-left:16px; margin-right:16px; }
    .org-dash .modal-edit-org .foot-note{ display:none; }
  }
  .org-dash .form-field label{ display:block; font-size:11.5px; font-weight:600; color:var(--ink-soft); margin-bottom:6px; letter-spacing:0.02em; }
  .org-dash .form-field input, .org-dash .form-field textarea, .org-dash .modal-edit-org .form-field select{
    width:100%; font-family:'Inter', sans-serif; font-size:13.5px; color:var(--ink);
    background:var(--glass-solid); border:1px solid var(--glass-border); border-radius:11px;
    padding:11px 14px; outline:none; transition:border-color .18s ease, box-shadow .18s ease;
  }
  .org-dash .modal-edit-org .form-field input, .org-dash .modal-edit-org .form-field select{ min-height:40px; padding:8px 12px; }
  .org-dash .modal-edit-org .form-field textarea{ padding:9px 12px; resize:vertical; }
  .org-dash .form-field input:focus, .org-dash .form-field textarea:focus, .org-dash .modal-edit-org .form-field select:focus{
    border-color:rgba(8,124,193,0.5); box-shadow:0 0 0 3px var(--accent-soft);
  }
  .org-dash .form-field .mono{ font-family:'IBM Plex Mono', monospace; font-size:13px; }
  .org-dash .modal-foot{
    display:flex; justify-content:flex-end; gap:10px; padding:16px 26px;
    border-top:1px solid var(--glass-border); background:rgba(28,24,40,0.025);
  }

  .org-dash .toast{
    position:fixed; bottom:26px; right:26px; z-index:70;
    display:flex; align-items:center; gap:10px; padding:14px 18px; border-radius:14px;
    font-size:13.5px; font-weight:600; color:#fff; box-shadow:0 18px 40px -14px rgba(28,24,40,0.4);
    animation:org-rise .4s cubic-bezier(.2,.7,.3,1) both;
  }
  .org-dash .toast-success{ background:var(--success); }
  .org-dash .toast-danger{ background:var(--danger); }
  .org-dash .toast button{
    background:transparent; border:none; color:#fff; cursor:pointer; padding:2px; display:flex; align-items:center;
    border-radius:6px; margin-left:2px;
  }
  .org-dash .toast button:hover{ background:rgba(255,255,255,0.18); }
`;

const STATUS_STYLES = {
  active: { bg: "rgba(23,138,80,0.11)", color: "#178A50", border: "rgba(23,138,80,0.22)" },
  success: { bg: "rgba(23,138,80,0.11)", color: "#178A50", border: "rgba(23,138,80,0.22)" },
  approved: { bg: "rgba(8,124,193,0.10)", color: "#0B3554", border: "rgba(8,124,193,0.22)" },
  info: { bg: "rgba(8,124,193,0.10)", color: "#0B3554", border: "rgba(8,124,193,0.22)" },
  pending: { bg: "rgba(217,121,30,0.12)", color: "#B8600F", border: "rgba(217,121,30,0.25)" },
  on_hold: { bg: "rgba(217,121,30,0.12)", color: "#B8600F", border: "rgba(217,121,30,0.25)" },
  suspended: { bg: "rgba(214,48,76,0.10)", color: "#D6304C", border: "rgba(214,48,76,0.25)" },
  rejected: { bg: "rgba(214,48,76,0.10)", color: "#D6304C", border: "rgba(214,48,76,0.25)" },
  deactivated: { bg: "var(--muted-soft)", color: "var(--muted)", border: "var(--muted-border)" },
};

function StatusPill({ status }) {
  if (!status) return <span className="dim">—</span>;
  const key = String(status).toLowerCase();
  const s = STATUS_STYLES[key] || STATUS_STYLES.deactivated;
  return (
    <span className="status-pill" style={{ background: s.bg, color: s.color, borderColor: s.border }}>
      <span className="dot" />
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

const DetailRow = ({ label, value, mono, faint, pill }) => (
  <div className="row">
    <span className="label">{label}</span>
    {pill ? (
      <span className="value"><StatusPill status={value} /></span>
    ) : (
      <span className={`value ${mono ? "mono" : ""} ${faint ? "faint" : ""}`}>{value || "—"}</span>
    )}
  </div>
);

const StatTile = ({ glowColor, label, value, sub, valueColor }) => (
  <div className="glass stat-tile">
    <div className="glow" style={{ background: glowColor }} />
    <p className="stat-label">{label}</p>
    <p className="stat-value" style={valueColor ? { color: valueColor } : undefined}>{value}</p>
    <p className="stat-sub">{sub}</p>
  </div>
);

const EditField = ({ id, label, value, onChange, textarea, mono, required, hint, error, maxLength, type = "text", placeholder }) => {
  const Tag = textarea ? "textarea" : "input";
  return (
    <div className="form-field">
      <label htmlFor={id}>{label}{required && <span className="req" aria-hidden="true"> *</span>}</label>
      <Tag
        id={id}
        type={textarea ? undefined : type}
        value={value || ""}
        onChange={(e) => onChange(e.target.value)}
        rows={textarea ? 2 : undefined}
        className={[mono ? "mono" : "", error ? "has-error" : ""].filter(Boolean).join(" ") || undefined}
        aria-invalid={error ? "true" : undefined}
        aria-describedby={error ? `${id}-error` : undefined}
        maxLength={maxLength}
        placeholder={placeholder}
      />
      {error ? <p className="field-error" id={`${id}-error`}>{error}</p> : hint ? <p className="field-hint">{hint}</p> : null}
    </div>
  );
};

// Read-only jurisdiction value with a lock: the organization's country, currency and state drive payroll.
const LockedField = ({ label, value, empty = "Not set" }) => (
  <div className="form-field locked-field">
    <span className="locked-label"><Lock className="w-3 h-3" aria-hidden="true" /> {label}</span>
    <div className={`locked-value${value ? "" : " is-empty"}`} aria-readonly="true">{value || empty}</div>
  </div>
);

function WorkforceRing({ total, active, hrAdmins }) {
  const safeTotal = total || 0;
  const safeActive = active || 0;
  const safeHr = hrAdmins || 0;
  const unassigned = safeTotal - safeActive - safeHr;
  const pct = (n) => (safeTotal ? Math.round((n / safeTotal) * 100) : 0);
  const circumference = 2 * Math.PI * 78;
  const activeLen = (safeActive / Math.max(safeTotal, 1)) * circumference;
  const hrLen = (safeHr / Math.max(safeTotal, 1)) * circumference;

  return (
    <div className="workforce-body">
      <div className="ring-wrap">
        <svg width="190" height="190" viewBox="0 0 190 190">
          <defs>
            <linearGradient id="orgActiveGrad" x1="0" y1="0" x2="1" y2="1">
              <stop offset="0%" stopColor="#087CC1" />
              <stop offset="100%" stopColor="#0B3554" />
            </linearGradient>
          </defs>
          <circle cx="95" cy="95" r="78" fill="none" stroke="rgba(28,24,40,0.07)" strokeWidth="16" />
          <circle
            cx="95" cy="95" r="78" fill="none" stroke="url(#orgActiveGrad)" strokeWidth="16"
            strokeDasharray={`${activeLen} ${circumference}`} strokeDashoffset="0" strokeLinecap="round"
            transform="rotate(-90 95 95)"
          />
          <circle
            cx="95" cy="95" r="78" fill="none" stroke="#D9791E" strokeWidth="16"
            strokeDasharray={`${hrLen} ${circumference}`} strokeDashoffset={-activeLen} strokeLinecap="round"
            transform="rotate(-90 95 95)"
          />
        </svg>
        <div className="ring-center">
          <div className="num">{safeTotal}</div>
          <div className="lbl">Employees</div>
        </div>
      </div>

      <div className="legend">
        <div className="legend-row">
          <div className="legend-left"><span className="swatch" style={{ background: "linear-gradient(120deg,#087CC1,#0B3554)" }} />Active employees</div>
          <div className="legend-figs"><span className="count">{safeActive}</span><span className="pct">{pct(safeActive)}%</span></div>
        </div>
        <div className="legend-row">
          <div className="legend-left"><span className="swatch" style={{ background: "#D9791E" }} />HR admins</div>
          <div className="legend-figs"><span className="count">{safeHr}</span><span className="pct">{pct(safeHr)}%</span></div>
        </div>
        <div className="legend-row">
          <div className="legend-left"><span className="swatch" style={{ background: "rgba(28,24,40,0.12)" }} />Unassigned</div>
          <div className="legend-figs"><span className="count">{unassigned}</span><span className="pct">{pct(unassigned)}%</span></div>
        </div>
      </div>
    </div>
  );
}

const EMPLOYEE_STATUS_DOT = { teal: "#178A50", amber: "#D9791E", off: "#9D96AB" };
const ACTIVITY_DOT = { SUCCESS: "#178A50", PENDING: "#D9791E", INFO: "#087CC1" };

// Whole units, grouped the currency's own way (₹1,00,000 / A$100,000) —
// never a "$" for an org whose currency is unknown.
function fmtCurrency(amount, currencyCode) {
  if (amount == null) return "—";
  const info = getCurrencyInfo(currencyCode);
  const symbol = info?.symbol || currencyCode || "";
  const grouped = Math.round(Number(amount)).toLocaleString(`${info?.locale || "en-US"}-u-nu-latn`);
  return `${symbol}${/[A-Za-z]$/.test(symbol) ? " " : ""}${grouped}`;
}

function timeAgo(isoString) {
  const then = new Date(isoString).getTime();
  if (Number.isNaN(then)) return "";
  const diffMin = Math.round((Date.now() - then) / 60000);
  if (diffMin < 1) return "just now";
  if (diffMin < 60) return `${diffMin}m ago`;
  const diffHr = Math.round(diffMin / 60);
  if (diffHr < 24) return `${diffHr}h ago`;
  const diffDay = Math.round(diffHr / 24);
  return `${diffDay}d ago`;
}

export default function OrgAdminOrganizationPage() {
  const { refresh: refreshOrgContext } = useOrganization();
  const [org, setOrg] = useState(null);
  const [stats, setStats] = useState(null);
  const [activity, setActivity] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showEdit, setShowEdit] = useState(false);
  const [editForm, setEditForm] = useState({});
  const [editErrors, setEditErrors] = useState({});
  const [saveError, setSaveError] = useState(null);
  const [saving, setSaving] = useState(false);
  const modalBodyRef = useRef(null);
  const [uploadingLogo, setUploadingLogo] = useState(false);
  const [toast, setToast] = useState({ msg: null, type: "success" });

  const fetchAll = () => {
    setLoading(true);
    setError(null);
    Promise.all([
      getOrganizationDetails(),
      getOrganizationDashboardStats().catch(() => null),
      getOrganizationActivity(),
    ])
      .then(([orgData, statsData, activityData]) => {
        setOrg(orgData);
        setStats(statsData);
        setActivity(activityData);
      })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => { fetchAll(); }, []);

  const openEdit = () => {
    setEditForm(orgProfileForm(org));
    setEditErrors({});
    setSaveError(null);
    setShowEdit(true);
  };

  // Registration IDs for the organization's (fixed) country: TAN, PAN, GSTIN, signatory ...
  const editTaxFields = showEdit ? getJurisdictionTaxFields(getJurisdictionCode(org?.country)) : [];
  const editTaxInvalid = editTaxFields.find((f) => !isJurisdictionTaxValueValid(f, (editForm.taxIds || {})[f.key]));
  const editChanges = showEdit && org ? orgProfileChanges(org, editForm, editTaxFields) : {};
  const editDirty = Object.keys(editChanges).length > 0;
  const setField = (key, value) => {
    setEditForm((f) => ({ ...f, [key]: value }));
    if (editErrors[key]) setEditErrors((e) => ({ ...e, [key]: undefined }));
  };
  const setTaxId = (key, value) => setEditForm((f) => ({ ...f, taxIds: { ...(f.taxIds || {}), [key]: value } }));

  // Close / Cancel / Escape / clicking outside: ask first only when something was typed.
  const requestCloseEdit = () => {
    if (saving) return;
    if (editDirty && !window.confirm("Discard your changes?")) return;
    setShowEdit(false);
  };

  // ?edit=tax (a report's "Action needed"): open Edit organization at Tax & registration, once, when the page has loaded.
  const [searchParams, setSearchParams] = useSearchParams();
  const wantsTaxEdit = searchParams.get("edit") === "tax";
  const taxSectionRef = useRef(null);
  const openAtTax = useRef(false);
  useEffect(() => {
    if (!wantsTaxEdit || !org) return;
    openAtTax.current = true;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- one-shot: opens the window the link asked for
    openEdit();
    setSearchParams((prev) => { const next = new URLSearchParams(prev); next.delete("edit"); return next; }, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one-shot, once the organization has loaded
  }, [wantsTaxEdit, org]);

  // Open at the top every time, or at Tax & registration when a report sent the admin here.
  useEffect(() => {
    if (!showEdit || !modalBodyRef.current) return;
    modalBodyRef.current.scrollTop = 0;
    if (openAtTax.current) taxSectionRef.current?.scrollIntoView({ block: "start" });
    openAtTax.current = false;
  }, [showEdit]);

  // Escape closes (re-bound each render so it sees the latest form).
  useEffect(() => {
    if (!showEdit) return undefined;
    const onKey = (e) => { if (e.key === "Escape") requestCloseEdit(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const handleSave = async () => {
    if (saving || !editDirty) return;
    const errors = orgProfileErrors(editForm, org);
    setEditErrors(errors);
    if (Object.keys(errors).length || editTaxInvalid) {
      setSaveError("Fix the highlighted fields first.");
      return;
    }
    setSaving(true);
    setSaveError(null);
    try {
      // Only the changed profile fields; country, currency and state are never sent.
      await updateOrganizationDetails(editChanges);
      setShowEdit(false);
      setToast({ msg: "Organization details saved.", type: "success" });
      fetchAll();
      refreshOrgContext();
    } catch (err) {
      // Keep the modal open with what was typed.
      setSaveError(orgSaveErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const handleLogoChange = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file) return;
    const ext = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
    if (!["image/jpeg", "image/jpg", "image/png", "image/svg+xml"].includes(file.type) || ![".jpg", ".jpeg", ".png", ".svg"].includes(ext)) {
      setToast({ msg: "Logo must be a JPG, PNG or SVG image.", type: "error" });
      return;
    }
    if (file.size > 2 * 1024 * 1024) {
      setToast({ msg: "Logo must be smaller than 2 MB.", type: "error" });
      return;
    }
    setUploadingLogo(true);
    try {
      const updated = await uploadOrganizationLogo(file);
      setOrg(updated);
      refreshOrgContext();
      setToast({ msg: "Logo updated successfully.", type: "success" });
    } catch (err) {
      setToast({ msg: err.response?.data?.detail || err.message || "Failed to upload logo.", type: "error" });
    } finally {
      setUploadingLogo(false);
    }
  };

  if (loading) {
    return (
      <div className="org-dash">
        <style>{styles}</style>
        <div className="orb orb-1" />
        <div className="orb orb-2" />
        <div className="grain" />
        <div className="page">
          <div className="glass" style={{ padding: 60, textAlign: "center" }}>
            <div className="dim">Loading organization details...</div>
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="org-dash">
        <style>{styles}</style>
        <div className="orb orb-1" />
        <div className="orb orb-2" />
        <div className="grain" />
        <div className="page">
          <div className="banner">
            <div className="banner-icon">!</div>
            <div className="banner-text">
              <b>Unable to load organization details. Please try again.</b>
            </div>
            <button className="btn btn-ghost" onClick={fetchAll}>
              <RefreshCw className="w-3.5 h-3.5" /> Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (!org) {
    return (
      <div className="org-dash">
        <style>{styles}</style>
        <div className="orb orb-1" />
        <div className="orb orb-2" />
        <div className="grain" />
        <div className="page">
          <div className="glass" style={{ padding: 60, textAlign: "center" }}>
            <div className="dim">No organization details found.</div>
          </div>
        </div>
      </div>
    );
  }

  const totalEmployees = org.total_employees || 0;
  const activeEmployees = org.active_employees || 0;
  const hrAdmins = org.hr_admins || 0;
  const regDate = org.created_at ? new Date(org.created_at).toLocaleDateString() : "—";
  const deptData = stats?.department_headcount || [];
  const employeeData = stats?.recent_employees || [];

  // Jurisdiction-aware tax/registration identifiers: when the organization has
  // structured tax_identifiers (e.g. India GSTIN/PAN/CIN), show each labelled
  // row; otherwise fall back to the legacy single tax_no.
  const orgTaxIds = (org.tax_identifiers || {});
  const orgTaxFields = getRegistrationTaxFields(getJurisdictionCode(org.country));
  const orgTaxRows = orgTaxFields
    .map((f) => (orgTaxIds[f.key] ? { label: f.label, value: orgTaxIds[f.key] } : null))
    .filter(Boolean);
  const taxRows = orgTaxRows.length
    ? orgTaxRows
    : (org.tax_no ? [{ label: "Tax Registration No.", value: org.tax_no }] : []);

  // Currency: use the explicit org override, otherwise derive from jurisdiction
  const resolvedCurrency = org.currency || getCurrencyForJurisdiction(getJurisdictionCode(org.country))?.code || "";
  const currencyInfo = getCurrencyInfo(resolvedCurrency);

  return (
    <div className="org-dash">
      <style>{styles}</style>
      <div className="orb orb-1" />
      <div className="orb orb-2" />
      <div className="grain" />

      <div className="page">

        <div className="hero rise" style={{ animationDelay: ".05s" }}>
          <div>
            <h1 className="title">My Organization</h1>
            <p className="subtitle">A live record of your organization&apos;s identity, contacts, and workforce.</p>
          </div>
          <div className="head-actions">
            <button className="btn btn-primary" onClick={openEdit}>Edit organization</button>
          </div>
        </div>

        <div className="id-card glass rise" style={{ animationDelay: ".1s" }}>
          <div className="id-left">
            <div className="org-mark">
              {org.logo_data_uri ? (
                <img src={org.logo_data_uri} alt="" style={{ width: "100%", height: "100%", objectFit: "contain", borderRadius: 16 }} />
              ) : (
                <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                  <path d="M4 21V7L12 3L20 7V21H4Z" stroke="#fff" strokeWidth="1.7" strokeLinejoin="round" />
                  <path d="M9 21V14H15V21" stroke="#fff" strokeWidth="1.7" strokeLinejoin="round" />
                </svg>
              )}
            </div>
            <div>
              <p className="org-name">{org.name}</p>
              <div className="org-meta">
                <span className="code-tag">{org.code}</span>
                <StatusPill status={org.status} />
                <span className="dim">·</span>
                <span>Admin&nbsp;<b style={{ color: "var(--ink)" }}>{org.admin_name || "—"}</b></span>
                <span className="dim">·</span>
                <span>{org.admin_email || "—"}</span>
              </div>
            </div>
          </div>
        </div>

        <div className="stat-strip rise" style={{ animationDelay: ".15s", gridTemplateColumns: "1fr 1fr" }}>
          <StatTile glowColor="var(--accent)" label="Total Employees" value={totalEmployees} sub="Across your organization" />
          <StatTile glowColor="var(--success)" label="Active" value={activeEmployees} sub={`${Math.round((activeEmployees / Math.max(totalEmployees, 1)) * 100)}% of workforce`} valueColor="var(--accent-deep)" />
        </div>

        <div className="section-label">Company Details</div>
        <div className="grid rise" style={{ animationDelay: ".2s" }}>
          <div className="glass">
            <div className="panel-head">
              <div className="panel-icon icon-violet">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M4 7h16M4 12h16M4 17h10" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>
              </div>
              <div>
                <p className="panel-title">Organization details</p>
                <p className="panel-sub">Core identity information</p>
              </div>
            </div>
            <div className="rows">
              <DetailRow label="Organization Name" value={org.name} />
              <DetailRow label="Organization Code" value={org.code} mono />
              <DetailRow label="Company Type" value={org.company_type} />
              {taxRows.map((r) => (
                <DetailRow key={r.label} label={r.label} value={r.value} mono />
              ))}
              <DetailRow label="Organization Admin" value={org.admin_name} />
              <DetailRow label="Admin Email" value={org.admin_email} />
              <DetailRow label="Organization Status" value={org.status} pill />
              <DetailRow label="Registered On" value={regDate} mono />
            </div>
          </div>

          <div className="glass">
            <div className="panel-head">
              <div className="panel-icon icon-amber">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M12 21s-7-6.1-7-11a7 7 0 0 1 14 0c0 4.9-7 11-7 11Z" stroke="currentColor" strokeWidth="1.8" /><circle cx="12" cy="10" r="2.4" stroke="currentColor" strokeWidth="1.8" /></svg>
              </div>
              <div>
                <p className="panel-title">Location &amp; jurisdiction</p>
                <p className="panel-sub">Registered address details</p>
              </div>
            </div>
            <div className="rows">
              <DetailRow label="Industry" value={org.industry} />
              <DetailRow label="Address" value={org.address} />
              <DetailRow label="City" value={org.city} />
              <DetailRow label="State" value={org.state} />
              <DetailRow label="Country" value={org.country} />
              <DetailRow
                label="Currency"
                value={currencyInfo ? `${currencyInfo.symbol} ${currencyInfo.name} (${resolvedCurrency})` : resolvedCurrency || "—"}
              />
            </div>
          </div>
        </div>

        <div className="glass rise" style={{ marginBottom: 16, animationDelay: ".25s" }}>
          <div className="panel-head">
            <div className="panel-icon icon-amber">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><circle cx="9" cy="8" r="3" stroke="currentColor" strokeWidth="1.8" /><path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6" stroke="currentColor" strokeWidth="1.8" /><circle cx="18" cy="9" r="2.4" stroke="currentColor" strokeWidth="1.8" /><path d="M15.5 14.2C17.9 14.6 20 16.8 20 19.5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>
            </div>
            <div>
              <p className="panel-title">Workforce composition</p>
              <p className="panel-sub">{totalEmployees} total employees across your organization</p>
            </div>
          </div>
          <WorkforceRing total={totalEmployees} active={activeEmployees} hrAdmins={hrAdmins} />
          <div className="foot-note" style={{ margin: "0 24px 26px", paddingTop: 16 }}>
            <span><b>{Math.max(totalEmployees - activeEmployees, 0)}</b> seats inactive</span>
          </div>
        </div>

        <div className="section-label">Activity &amp; Metrics</div>

        <div className="stat-strip rise" style={{ animationDelay: ".3s" }}>
          <StatTile glowColor="var(--amber)" label="Departments" value={stats ? (stats.departments ?? 0) : "—"} sub="Across your organization" />
          <StatTile glowColor="var(--accent)" label="Designations" value={stats ? (stats.designations ?? 0) : "—"} sub="Distinct roles" />
          <StatTile glowColor="var(--success)" label="HR Admins" value={hrAdmins} sub="Managing payroll &amp; HR" />
          <StatTile glowColor="var(--danger)" label="Pending Leaves" value={stats ? (stats.pending_leave_requests ?? 0) : "—"} sub="Awaiting review" />
          <StatTile glowColor="var(--amber)" label="Pending Approvals" value={stats ? (stats.pending_approvals ?? 0) : "—"} sub="Need action" />
          <StatTile glowColor="var(--accent)" label="Monthly Payroll" value={stats ? fmtCurrency(stats.monthly_payroll, resolvedCurrency) : "—"} sub="Latest run total" valueColor="var(--accent-deep)" />
        </div>

        <div className="grid rise" style={{ animationDelay: ".35s" }}>
          <div className="glass">
            <div className="panel-head">
              <div className="panel-icon icon-violet">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><rect x="3" y="3" width="7" height="7" rx="1.5" stroke="currentColor" strokeWidth="1.8" /><rect x="14" y="3" width="7" height="7" rx="1.5" stroke="currentColor" strokeWidth="1.8" /><rect x="3" y="14" width="7" height="7" rx="1.5" stroke="currentColor" strokeWidth="1.8" /><rect x="14" y="14" width="7" height="7" rx="1.5" stroke="currentColor" strokeWidth="1.8" /></svg>
              </div>
              <div>
                <p className="panel-title">Headcount by Department</p>
                <p className="panel-sub">{deptData.length} department{deptData.length === 1 ? "" : "s"}</p>
              </div>
            </div>
            {deptData.length === 0 ? (
              <div className="empty-cell">No department data yet.</div>
            ) : (
              <div className="dept-list">
                {deptData.map((d) => (
                  <div key={d.name} className="dept-row">
                    <span className="dept-name">{d.name}</span>
                    <div className="dept-track"><div className="dept-fill" style={{ width: `${d.pct}%` }} /></div>
                    <span className="dept-count">{d.count}</span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="glass">
            <div className="panel-head">
              <div className="panel-icon icon-amber">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M4 6h16M4 12h16M4 18h16" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>
              </div>
              <div>
                <p className="panel-title">Organization Activity</p>
                <p className="panel-sub">Recent, real activity from your organization</p>
              </div>
            </div>
            {activity.length === 0 ? (
              <div className="empty-cell">No recent activity.</div>
            ) : (
              <div className="activity-list">
                {activity.map((a) => (
                  <div key={a.id} className="activity-row">
                    <span className="activity-dot" style={{ background: ACTIVITY_DOT[a.status] || "#9D96AB" }} />
                    <div>
                      <div className="activity-desc">{a.description}</div>
                      <div className="activity-time">{timeAgo(a.timestamp)}</div>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="glass rise" style={{ animationDelay: ".4s" }}>
          <div className="panel-head">
            <div className="panel-icon icon-violet">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><circle cx="12" cy="8" r="3.2" stroke="currentColor" strokeWidth="1.8" /><path d="M4.5 20c0-4.1 3.4-7.5 7.5-7.5s7.5 3.4 7.5 7.5" stroke="currentColor" strokeWidth="1.8" /></svg>
            </div>
            <div>
              <p className="panel-title">Recently Added Employees</p>
              <p className="panel-sub">{totalEmployees} total employees</p>
            </div>
          </div>
          <div style={{ overflowX: "auto" }}>
            <div className="overflow-x-auto">
              <table className="simple-table">
                <thead>
                  <tr>
                    <th>Employee</th>
                    <th>Department</th>
                    <th>Designation</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {employeeData.length === 0 ? (
                    <tr><td colSpan={4} className="empty-cell">No employees found.</td></tr>
                  ) : employeeData.map((e, idx) => (
                    <tr key={e.name || idx}>
                      <td>
                        <div className="emp-cell">
                          <span className="emp-avatar">{e.initials}</span>
                          <span>{e.name}</span>
                        </div>
                      </td>
                      <td>{e.dept || "—"}</td>
                      <td>{e.designation || "—"}</td>
                      <td>
                        <span className="status-dot">
                          <span className="dot" style={{ background: EMPLOYEE_STATUS_DOT[e.statusColor] || EMPLOYEE_STATUS_DOT.off }} />
                          {e.status}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>

      </div>

      {toast.msg && (
        <div className={`toast ${toast.type === "success" ? "toast-success" : "toast-danger"}`}>
          {toast.type === "success" ? <CheckCircle className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
          {toast.msg}
          <button onClick={() => setToast({ msg: null })}><X className="w-3.5 h-3.5" /></button>
        </div>
      )}

      {showEdit && (
        <div className="modal-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) requestCloseEdit(); }}>
          <div className="glass modal modal-edit-org" role="dialog" aria-modal="true" aria-labelledby="edit-org-title">
            <div className="modal-head">
              <div>
                <h2 className="modal-title" id="edit-org-title">Edit organization</h2>
                <p className="modal-sub">Update your organization&apos;s profile. Jurisdiction and payroll settings are fixed.</p>
              </div>
              <button type="button" className="modal-close" onClick={requestCloseEdit} aria-label="Close"><X className="w-4 h-4" /></button>
            </div>
            <div className="modal-body" ref={modalBodyRef}>
              <section className="form-section">
                <h3 className="form-section-title">Organization information</h3>
                <div className="logo-picker">
                  <div className="logo-preview">
                    {org.logo_data_uri ? (
                      <img src={org.logo_data_uri} alt="" />
                    ) : (
                      <svg width="24" height="24" viewBox="0 0 24 24" fill="none"><path d="M4 21V7L12 3L20 7V21H4Z" stroke="#fff" strokeWidth="1.7" strokeLinejoin="round" /></svg>
                    )}
                  </div>
                  <div>
                    <label className="btn btn-ghost" style={{ cursor: uploadingLogo ? "not-allowed" : "pointer" }}>
                      <Upload className="w-3.5 h-3.5" />
                      {uploadingLogo ? "Uploading…" : "Upload logo"}
                      <input
                        type="file"
                        accept="image/jpeg,image/jpg,image/png,.jpg,.jpeg,.png,.svg,image/svg+xml"
                        onChange={handleLogoChange}
                        disabled={uploadingLogo}
                        style={{ display: "none" }}
                      />
                    </label>
                    <p className="field-hint">PNG, JPG or SVG, up to 2 MB. Saved straight away.</p>
                  </div>
                </div>
                <EditField id="org-name" label="Organization name" required value={editForm.name} maxLength={ORG_NAME_MAX}
                  onChange={(v) => setField("name", v)} error={editErrors.name} />
              </section>

              <section className="form-section">
                <h3 className="form-section-title">Business information</h3>
                <div className="form-grid">
                  <EditField id="org-company-type" label="Company type" value={editForm.companyType}
                    onChange={(v) => setField("companyType", v)}
                    hint="Shown on statutory forms (for India, also the employer category)." />
                  <EditField id="org-industry" label="Industry" value={editForm.industry} onChange={(v) => setField("industry", v)} />
                </div>
              </section>

              <section className="form-section">
                <h3 className="form-section-title">Registered address</h3>
                <EditField id="org-address" label="Address" value={editForm.address} onChange={(v) => setField("address", v)} textarea />
                <div className="form-grid">
                  <EditField id="org-city" label="City" value={editForm.city} onChange={(v) => setField("city", v)} />
                </div>
              </section>

              <section className="form-section locked-section" aria-label="Jurisdiction and payroll (read-only)">
                <h3 className="form-section-title"><Lock className="w-3.5 h-3.5" aria-hidden="true" /> Jurisdiction &amp; payroll</h3>
                <p className="locked-note">
                  Organization jurisdiction is permanently fixed. It was set at registration and drives tax, statutory
                  deductions and contributions. Contact support if it was registered wrongly.
                </p>
                <div className="form-grid form-grid-3">
                  <LockedField label="Country" value={org.country} empty="Not set – contact support" />
                  <LockedField label="Currency" value={org.currency || getCurrencyForJurisdiction(getJurisdictionCode(org.country))?.code} />
                  <LockedField label="State / region" value={org.state} />
                </div>
              </section>

              <section className="form-section">
                <h3 className="form-section-title">Contact information</h3>
                <div className="form-grid">
                  <EditField id="org-email" label="Contact email" type="email" value={editForm.email}
                    onChange={(v) => setField("email", v)} error={editErrors.email} placeholder="payroll@company.com" />
                  <EditField id="org-phone" label="Contact phone" type="tel" value={editForm.phone}
                    onChange={(v) => setField("phone", v)} error={editErrors.phone} placeholder="+44 7700 900123" />
                </div>
              </section>

              {editTaxFields.length > 0 && (
                <section className="form-section" ref={taxSectionRef}>
                  <h3 className="form-section-title">Tax &amp; registration</h3>
                  <p className="field-hint" style={{ marginTop: -4 }}>
                    Used on payslips, reports and statutory forms. Changes here also update Company Compliance.
                  </p>
                  <div className="form-grid">
                    {editTaxFields.map((f) => {
                      const value = (editForm.taxIds || {})[f.key] || "";
                      const invalid = !isJurisdictionTaxValueValid(f, value);
                      return f.options ? (
                        <div className="form-field" key={f.key}>
                          <label htmlFor={`org-tax-${f.key}`}>{f.label}</label>
                          <select id={`org-tax-${f.key}`} value={value} onChange={(e) => setTaxId(f.key, e.target.value)}>
                            <option value="">Not set</option>
                            {f.options.map((o) => <option key={o} value={o}>{o}</option>)}
                          </select>
                        </div>
                      ) : (
                        <EditField key={f.key} id={`org-tax-${f.key}`}
                          label={f.primary ? `${f.label} (main tax number)` : f.label} value={value}
                          onChange={(v) => setTaxId(f.key, f.complianceOnly ? v : v.toUpperCase())}
                          mono={!f.complianceOnly}
                          error={invalid ? `Not a valid ${f.label} (e.g. ${f.example}).` : undefined} />
                      );
                    })}
                  </div>
                </section>
              )}
            </div>
            {saveError && (
              <div className="save-error" role="alert">
                <AlertTriangle className="w-4 h-4" aria-hidden="true" /> {saveError}
              </div>
            )}
            <div className="modal-foot">
              <span className="foot-note">{editDirty ? "Unsaved changes" : "No changes yet"}</span>
              <button type="button" className="btn btn-ghost" onClick={requestCloseEdit} disabled={saving}>Cancel</button>
              <button type="button" className="btn btn-primary" onClick={handleSave} disabled={saving || !editDirty || Boolean(editTaxInvalid)}
                title={editTaxInvalid ? `Fix ${editTaxInvalid.label} first` : !editDirty ? "Nothing to save yet" : undefined}>
                {saving ? "Saving…" : "Save changes"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
