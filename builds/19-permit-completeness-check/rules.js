// Checklist rules, the same logic as rules.py. pipeline.py pastes this file into the n8n
// "Rules check" Code node (with CONFIG = checklist + license registry) and runs it with node
// against every application to prove both versions agree.
function blank(v) {
  return v === null || v === undefined || v === '' || (typeof v === 'object' && Object.keys(v).length === 0);
}

function feeDue(ptype, valuation, fees) {
  const f = fees[ptype];
  if ('flat' in f) return f.flat;
  return Math.round((f.base + f.per_1000 * Math.ceil(valuation / 1000)) * 100) / 100;
}

function checkRules(app, cfg) {
  const pt = cfg.permit_types[app.permit_type];
  const reqs = cfg.requirements;
  const out = [];
  const add = (rid, detail) => out.push({req_id: rid, section: reqs[rid].section, detail, source: 'rules'});

  // 1. required fields
  const missing = pt.required_fields.filter(f => blank(app[f]));
  if (missing.length) add('RF-FIELDS', 'Blank fields: ' + missing.map(f => cfg.field_labels[f]).join(', ') + '.');

  // 2. fee matches valuation
  if (!blank(app.valuation_usd) && !blank(app.fee_paid_usd)) {
    const due = feeDue(app.permit_type, app.valuation_usd, cfg.fees);
    const paid = app.fee_paid_usd;
    if (Math.abs(paid - due) > 0.5) {
      add('RF-FEE', `Fee paid $${paid.toFixed(2)}; fee due $${due.toFixed(2)} for a valuation of $${app.valuation_usd}; difference $${(due - paid).toFixed(2)}.`);
    }
  }

  // 3. licensed contractor where required
  if (app.owner_builder) {
    if (!pt.owner_builder_allowed) add('RF-LICENSE', 'Owner-builder is not allowed for this permit type; a licensed contractor is required.');
    else if (!app.owner_builder_affidavit_signed) add('RF-LICENSE', 'Owner-builder listed, but the owner-builder affidavit is not signed.');
  } else {
    const licNo = app.contractor_license;
    const lic = licNo ? cfg.registry[licNo] : undefined;
    if (!licNo) add('RF-LICENSE', 'No contractor license number given.');
    else if (!lic) add('RF-LICENSE', `License ${licNo} is not in the state registry.`);
    else if (lic.status !== 'active' || lic.expires < app.submitted) {
      const state = lic.status !== 'active' ? lic.status : 'expired ' + lic.expires;
      add('RF-LICENSE', `License ${licNo} (${lic.name}) is ${state}.`);
    } else if (!pt.license_classes.includes(lic.class)) {
      add('RF-LICENSE', `License ${licNo} is class ${lic.class}; this work needs class ` + pt.license_classes.join(' or ') + '.');
    }
  }

  // 4. setbacks against zoning
  const sb = app.proposed_setbacks_ft;
  if (pt.setbacks_apply && !blank(sb) && app.zone in cfg.zones) {
    const z = cfg.zones[app.zone];
    const mins = {front: z.front, rear: pt.rear_min_override_ft ?? z.rear, left_side: z.side, right_side: z.side};
    const short = [];
    for (const [line, m] of Object.entries(mins)) {
      const v = sb[line];
      if (typeof v !== 'number' || !Number.isFinite(v)) short.push(`setback to ${line.replace('_', ' ')} not given`);
      else if (v < m) short.push(`${line.replace('_', ' ')} ${v} ft (minimum ${m} ft)`);
    }
    if (short.length) add('RF-SETBACK', `Zone ${app.zone}: ` + short.join('; ') + '.');
  }
  return out;
}
