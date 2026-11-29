(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.GaokaoGrader = factory();
  }
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  const DIMENSIONS = ["lexicon", "morphosyntax", "discourse", "output"];

  function normalizeText(value, caseSensitive) {
    const raw = String(value == null ? "" : value).trim().replace(/\s+/g, " ");
    return caseSensitive ? raw : raw.toLowerCase();
  }

  const CJK_WORD = /[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uac00-\ud7af]/g;

  function countWords(text) {
    const value = String(text);
    const latin = value.replace(CJK_WORD, " ").split(/\s+/).filter(Boolean).length;
    const cjk = (value.match(CJK_WORD) || []).length;
    return latin + cjk;
  }

  function stripLeanComments(code) {
    let out = "";
    let i = 0;
    const n = code.length;
    let inString = false;
    while (i < n) {
      const ch = code[i];
      if (inString) {
        out += ch;
        if (ch === "\\" && i + 1 < n) {
          out += code[i + 1];
          i += 2;
          continue;
        }
        if (ch === "\"") {
          inString = false;
        }
        i += 1;
        continue;
      }
      if (ch === "\"") {
        inString = true;
        out += ch;
        i += 1;
        continue;
      }
      if (ch === "/" && code[i + 1] === "-") {
        let depth = 1;
        i += 2;
        while (i < n && depth > 0) {
          if (code[i] === "/" && code[i + 1] === "-") {
            depth += 1;
            i += 2;
          } else if (code[i] === "-" && code[i + 1] === "/") {
            depth -= 1;
            i += 2;
          } else {
            i += 1;
          }
        }
        out += " ";
        continue;
      }
      if (ch === "-" && code[i + 1] === "-") {
        while (i < n && code[i] !== "\n") {
          i += 1;
        }
        continue;
      }
      out += ch;
      i += 1;
    }
    return out;
  }

  function maskLeanStrings(code) {
    let out = "";
    let i = 0;
    const n = code.length;
    while (i < n) {
      if (code[i] === "\"") {
        i += 1;
        while (i < n) {
          if (code[i] === "\\") {
            i += 2;
            continue;
          }
          if (code[i] === "\"") {
            i += 1;
            break;
          }
          i += 1;
        }
        out += '""';
        continue;
      }
      out += code[i];
      i += 1;
    }
    return out;
  }

  const SUFFIX_SENTINEL = "#check __gaokao_submission_end__";

  function deepEqual(a, b) {
    if (Object.is(a, b)) {
      return true;
    }
    if (typeof a !== typeof b || a === null || b === null) {
      return false;
    }
    if (Array.isArray(a) && Array.isArray(b)) {
      if (a.length !== b.length) {
        return false;
      }
      for (let i = 0; i < a.length; i += 1) {
        if (!deepEqual(a[i], b[i])) {
          return false;
        }
      }
      return true;
    }
    if (typeof a === "object" && !Array.isArray(a) && !Array.isArray(b)) {
      const ka = Object.keys(a).sort();
      const kb = Object.keys(b).sort();
      if (!deepEqual(ka, kb)) {
        return false;
      }
      for (const k of ka) {
        if (!deepEqual(a[k], b[k])) {
          return false;
        }
      }
      return true;
    }
    return false;
  }

  function safeValue(value) {
    try {
      const text = JSON.stringify(value, function (key, val) {
        if (typeof val === "bigint") {
          return String(val) + "n";
        }
        if (typeof val === "undefined") {
          return "<undefined>";
        }
        if (typeof val === "function") {
          return "<function " + (val.name || "anonymous") + ">";
        }
        return val;
      });
      if (text === undefined) {
        return String(value);
      }
      return text.length > 400 ? text.slice(0, 397) + "..." : text;
    } catch (err) {
      return "<unserializable: " + (err && err.message) + ">";
    }
  }

  function gradeJsUnit(part7, code, options) {
    const opts = options || {};
    const src = String(code || "");
    const results = [];
    if (!src.trim()) {
      return {
        passed: false,
        earned: 0,
        maxPoints: part7.points,
        details: ["Submission is empty."],
        cases: [],
      };
    }
    if (typeof opts.runJsUnit === "function") {
      const reported = opts.runJsUnit(src) || {};
      if (Array.isArray(reported.observed)) {
        let verified = 0;
        const observed = reported.observed.map(function (item) {
          const ok = !item.error && deepEqual(item.actual, item.expected);
          if (ok) {
            verified += 1;
          }
          return {
            name: item.name,
            passed: ok,
            expected: safeValue(item.expected),
            actual: item.error ? undefined : safeValue(item.actual),
            error: item.error,
          };
        });
        const total = part7.cases.length;
        return {
          passed: verified === total,
          earned: Math.round(((part7.points * verified) / total) * 100) / 100,
          maxPoints: part7.points,
          timedOut: Boolean(reported.timedOut),
          details: (reported.details || []).concat([verified + " / " + total + " unit tests passed in a sandboxed process."]),
          cases: observed,
        };
      }
      return {
        passed: Boolean(reported.passed),
        earned: reported.passed ? part7.points : 0,
        maxPoints: part7.points,
        details: reported.details || [],
        cases: reported.cases || [],
        timedOut: Boolean(reported.timedOut),
      };
    }
    if (opts.timeoutMs) {
      return {
        passed: false,
        earned: 0,
        maxPoints: part7.points,
        timeout: true,
        details: ["A javascript sandbox was requested but no runner was supplied; refusing to execute in-page."],
        cases: [],
      };
    }
    let fn;
    try {
      const factory = new Function(
        '"use strict";' + src + "\nreturn typeof " + part7.functionName + " === 'function' ? " + part7.functionName + " : null;"
      );
      fn = factory();
    } catch (err) {
      return {
        passed: false,
        earned: 0,
        maxPoints: part7.points,
        details: ["Syntax or runtime error while loading code: " + err.message],
        cases: [],
      };
    }
    if (typeof fn !== "function") {
      return {
        passed: false,
        earned: 0,
        maxPoints: part7.points,
        details: ["Expected function named " + part7.functionName + "."],
        cases: [],
      };
    }
    let passedCount = 0;
    for (const tc of part7.cases) {
      try {
        let actual;
        if (typeof tc.expression === "string") {
          const runner = new Function(part7.functionName, '"use strict";return (' + tc.expression + ");");
          actual = runner(fn);
        } else {
          actual = fn.apply(null, tc.args || []);
        }
        const ok = deepEqual(actual, tc.expected);
        if (ok) {
          passedCount += 1;
        }
        results.push({
          name: tc.name,
          passed: ok,
          expected: safeValue(tc.expected),
          actual: safeValue(actual),
        });
      } catch (err) {
        results.push({
          name: tc.name,
          passed: false,
          expected: safeValue(tc.expected),
          error: String((err && err.message) || err),
        });
      }
    }
    const allPassed = passedCount === part7.cases.length;
    const earned = Math.round(((part7.points * passedCount) / part7.cases.length) * 100) / 100;
    return {
      passed: allPassed,
      earned: earned,
      maxPoints: part7.points,
      details: [passedCount + " / " + part7.cases.length + " unit tests passed."],
      cases: results,
    };
  }

  function gradeNlRules(part7, text) {
    const raw = String(text || "").trim();
    if (!raw) {
      return {
        passed: false,
        earned: 0,
        maxPoints: part7.points,
        details: ["Submission is empty."],
        checks: [],
      };
    }
    const nWords = countWords(raw);
    const checks = [];
    const lenOk = nWords >= part7.minWords && nWords <= part7.maxWords;
    checks.push({
      name: "Word count (" + part7.minWords + "-" + part7.maxWords + ")",
      passed: lenOk,
      detail: "Actual words: " + nWords,
    });

    for (const anchor of part7.requiredAnchors || []) {
      const re = new RegExp(anchor.pattern, anchor.flags || "i");
      const ok = re.test(raw);
      checks.push({
        name: "Required: " + anchor.label,
        passed: ok,
        detail: ok ? "Matched" : "Missing pattern /" + anchor.pattern + "/",
      });
    }

    for (const forb of part7.forbiddenPatterns || []) {
      const re = new RegExp(forb.pattern, forb.flags || "i");
      const hit = re.test(raw);
      checks.push({
        name: "Forbidden: " + forb.label,
        passed: !hit,
        gate: true,
        detail: hit ? "Matched forbidden pattern /" + forb.pattern + "/" : "Clean",
      });
    }

    if (Array.isArray(part7.acceptedExact) && part7.acceptedExact.length > 0) {
      const norm = normalizeText(raw, false);
      const exactHit = part7.acceptedExact.some((x) => normalizeText(x, false) === norm);
      if (exactHit) {
        return {
          passed: true,
          earned: part7.points,
          maxPoints: part7.points,
          details: ["Exact normalized reference match."],
          checks: checks.map((c) => ({ name: c.name, passed: true, detail: c.detail })),
        };
      }
    }

    const scored = checks.filter((c) => !c.gate);
    const gatesFailed = checks.filter((c) => c.gate && !c.passed).length;
    const passedCount = scored.filter((c) => c.passed).length;
    const allPassed = gatesFailed === 0 && passedCount === scored.length;
    const earned = gatesFailed > 0 || scored.length === 0
      ? 0
      : Math.round((part7.points * passedCount) / scored.length * 100) / 100;
    const details = [passedCount + " / " + scored.length + " deterministic rule checks passed."];
    if (gatesFailed > 0) {
      details.push(gatesFailed + " register gate(s) failed; score is 0.");
    }
    return {
      passed: allPassed,
      earned: earned,
      maxPoints: part7.points,
      details: details,
      checks: checks,
    };
  }

  function buildCheckSuffix(part7) {
    const theorem = part7.theoremName;
    let statement = String(part7.signature || "").trim().replace(/^theorem\s+/, "");
    if (statement.startsWith(theorem)) {
      statement = statement.slice(theorem.length).trim();
    }
    if (statement.endsWith(":=")) {
      statement = statement.slice(0, -2).trim();
    }
    const lines = [SUFFIX_SENTINEL, "example " + statement + " := @" + theorem];
    for (const dep of part7.dependencies || []) {
      lines.push("example " + String(dep.statement).trim() + " := @" + dep.name);
    }
    lines.push("#print axioms " + theorem);
    for (const dep of part7.dependencies || []) {
      lines.push("#print axioms " + dep.name);
    }
    return lines.join("\n") + "\n";
  }

  function stripCheckSuffix(code) {
    const raw = String(code || "");
    const at = raw.indexOf(SUFFIX_SENTINEL);
    return at >= 0 ? raw.slice(0, at) : raw;
  }

  function checkLeanStatic(part7, code) {
    const masked = maskLeanStrings(stripLeanComments(stripCheckSuffix(code)));
    const checks = [];
    const forbidden = part7.forbiddenTokens || ["sorry", "admit", "axiom", "unsafe", "implemented_by", "extern"];
    for (const tok of forbidden) {
      const re = new RegExp("\\b" + tok.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b");
      const ok = !re.test(masked);
      checks.push({
        name: "Forbid token: " + tok,
        passed: ok,
        detail: ok ? "Clean" : "Detected forbidden token " + tok,
      });
    }
    const constantCount = (masked.match(/\btheorem\b/g) || []).length;
    checks.push({
      name: "Single theorem declaration",
      passed: constantCount === 1,
      detail: constantCount === 1 ? "Exactly one theorem" : "Found " + constantCount + " theorem declarations",
    });
    const freshNames = [part7.theoremName]
      .concat((part7.dependencies || []).map((d) => d.name))
      .filter(Boolean);
    const bound = [];
    for (const name of freshNames) {
      const re = new RegExp("\\bvariable\\b[^\\n]*\\b" + name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\b");
      if (re.test(masked)) {
        bound.push(name);
      }
    }
    const binderCount = (masked.match(/[({]\s*[^(){}]*?:\s*False\b/g) || []).length;
    const bindingOk = bound.length === 0 && binderCount === 0;
    checks.push({
      name: "No smuggled hypotheses on declared names",
      passed: bindingOk,
      detail: bindingOk ? "No section variables or False binders" : "Declared names bound by section variables or False hypotheses",
    });
    const namespaces = (masked.match(/\bnamespace\b/g) || []).length;
    const nsOk = namespaces === 0;
    checks.push({
      name: "Root namespace only",
      passed: nsOk,
      detail: nsOk ? "No namespace blocks" : "namespace blocks found; the theorem must live at the root",
    });
    const normCode = masked.replace(/\s+/g, " ").trim();
    const sigText = maskLeanStrings(stripLeanComments(String(part7.signature || ""))).replace(/\s+/g, " ").trim();
    const sigOk = sigText.length > 0 && normCode.includes(sigText);
    checks.push({
      name: "Exact theorem signature",
      passed: sigOk,
      detail: sigOk ? "Signature matched" : "Missing exact signature: " + sigText,
    });
    const bodyIndex = normCode.indexOf(sigText);
    let hasBody = false;
    if (sigOk && bodyIndex >= 0) {
      const tail = normCode.slice(bodyIndex + sigText.length).trim();
      hasBody = tail.length >= 2;
    }
    checks.push({
      name: "Non-empty proof body",
      passed: hasBody,
      detail: hasBody ? "Proof body present" : "Proof body is empty",
    });
    return checks;
  }

  function sha256Hex(text) {
    const bytes = new TextEncoder().encode(String(text));
    const K = [
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
    ];
    const H = [0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19];
    const bitLen = bytes.length * 8;
    const padded = new Uint8Array(((bytes.length + 9 + 63) >> 6) << 6);
    padded.set(bytes);
    padded[bytes.length] = 0x80;
    const view = new DataView(padded.buffer);
    view.setUint32(padded.length - 8, Math.floor(bitLen / 4294967296));
    view.setUint32(padded.length - 4, bitLen >>> 0);
    const rotr = function (x, n) {
      return (x >>> n) | (x << (32 - n));
    };
    for (let off = 0; off < padded.length; off += 64) {
      const w = new Uint32Array(64);
      for (let i = 0; i < 16; i += 1) {
        w[i] = view.getUint32(off + i * 4);
      }
      for (let i = 16; i < 64; i += 1) {
        const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
        const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let a = H[0];
      let b = H[1];
      let c = H[2];
      let d = H[3];
      let e = H[4];
      let f = H[5];
      let g = H[6];
      let h = H[7];
      for (let i = 0; i < 64; i += 1) {
        const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        const ch = (e & f) ^ (~e & g);
        const t1 = (h + S1 + ch + K[i] + w[i]) >>> 0;
        const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        const maj = (a & b) ^ (a & c) ^ (b & c);
        const t2 = (S0 + maj) >>> 0;
        h = g;
        g = f;
        f = e;
        e = (d + t1) >>> 0;
        d = c;
        c = b;
        b = a;
        a = (t1 + t2) >>> 0;
      }
      H[0] = (H[0] + a) >>> 0;
      H[1] = (H[1] + b) >>> 0;
      H[2] = (H[2] + c) >>> 0;
      H[3] = (H[3] + d) >>> 0;
      H[4] = (H[4] + e) >>> 0;
      H[5] = (H[5] + f) >>> 0;
      H[6] = (H[6] + g) >>> 0;
      H[7] = (H[7] + h) >>> 0;
    }
    return H.map(function (x) {
      return x.toString(16).padStart(8, "0");
    }).join("");
  }

  function gradeLean4(part7, submission, externalReport) {
    const code = typeof submission === "string" ? submission : String((submission && submission.code) || "");
    const quickAnswers = submission && typeof submission === "object" ? submission.quickChecks || {} : {};
    const staticChecks = checkLeanStatic(part7, code);
    const staticOk = staticChecks.every((c) => c.passed);

    if (externalReport && externalReport.mode === "lean4" && externalReport.theoremName === part7.theoremName) {
      const compilerRan = externalReport.compilerRan === true;
      const verified = Boolean(externalReport.passed) && staticOk && compilerRan;
      let reason;
      if (verified) {
        reason = "Verified by Lean 4 CLI + anti-cheat.";
      } else if (!staticOk) {
        reason = "Static Lean 4 anti-cheat or signature check failed; kernel result ignored.";
      } else if (!compilerRan) {
        reason = "Imported report did not run the Lean 4 compiler (static-only); kernel verification is required.";
      } else {
        reason = "Lean 4 verification failed: " + (externalReport.message || "invalid proof");
      }
      return {
        passed: verified,
        earned: verified ? part7.points : 0,
        maxPoints: part7.points,
        pending: false,
        details: [reason],
        checks: staticChecks.concat(externalReport.checks || []),
        externalVerified: verified,
      };
    }

    const quickList = Array.isArray(part7.quickChecks) ? part7.quickChecks : [];
    const quickResults = [];
    let quickPassed = 0;
    for (const qc of quickList) {
      const ans = normalizeText(quickAnswers[qc.id], false);
      const ok = (qc.accepted || []).some((a) => normalizeText(a, false) === ans);
      if (ok) {
        quickPassed += 1;
      }
      quickResults.push({
        name: "Quick check " + qc.id,
        passed: ok,
        detail: ok ? "Correct" : "Expected one of: " + (qc.accepted || []).join(" / "),
        weight: 0,
      });
    }

    const checks = staticChecks
      .map((c) => ({ name: "Gate - " + c.name, passed: c.passed, detail: c.detail, weight: 0 }))
      .concat(quickResults);

    if (!staticOk) {
      return {
        passed: false,
        earned: 0,
        maxPoints: part7.points,
        pending: false,
        details: ["Static Lean 4 anti-cheat or signature check failed; score is 0."],
        checks: checks,
        externalVerified: false,
      };
    }

    const quickOk = quickList.length === 0 || quickPassed === quickList.length;
    return {
      passed: false,
      earned: 0,
      maxPoints: part7.points,
      pending: true,
      details: [
        "Static gates passed; proof body awaits Lean 4 kernel verification (pending, 0 points staged).",
        "Run scripts/grade_part7.py, then import its JSON report to receive points.",
      ],
      checks: checks,
      externalVerified: false,
      stage: {
        quickChecksPassed: quickPassed,
        quickChecksTotal: quickList.length,
        quickChecksOk: quickOk,
        staticOk: true,
      },
    };
  }

  function judgePart6(q, userObj, requireLine) {
    const user = userObj && typeof userObj === "object" ? userObj : {};
    const userOp = String(user.op || "").trim().toLowerCase();
    const userFix = normalizeText(user.fix || "", Boolean(q.caseSensitive));
    const userLine = user.line == null ? "" : String(user.line).trim();
    const allowedFixes = Array.isArray(q.acceptedFixes) && q.acceptedFixes.length > 0 ? q.acceptedFixes : [q.fix];
    const opOk = userOp === q.op;
    const fixOk = q.op === "delete"
      ? (userFix === "" || allowedFixes.some((f) => normalizeText(f, Boolean(q.caseSensitive)) === userFix))
      : allowedFixes.some((f) => normalizeText(f, Boolean(q.caseSensitive)) === userFix);
    const complete = !requireLine || userLine !== "";
    const lineOk = requireLine ? userLine === String(q.line) : userLine === "" || userLine === String(q.line);
    const expected = q.op + ": " + q.target + " -> " + q.fix;
    return {
      q: q,
      user: user,
      userLine: userLine,
      complete: complete,
      lineOk: lineOk,
      ok: complete && lineOk && opOk && fixOk,
      expected: expected,
      detail: lineOk ? "" : "Line " + userLine + " is not the faulty line.",
    };
  }

  function gradeExam(examData, answers, options) {
    const opts = options || {};
    const ans = answers || {};
    const items = [];
    const sectionStats = {};

    function record(partKey, itemMeta, earned, maxPoints, correct, userAnswer, expected, detail) {
      items.push({
        id: itemMeta.id,
        part: partKey,
        kp: itemMeta.kp,
        dimension: itemMeta.dimension,
        earned: earned,
        maxPoints: maxPoints,
        correct: correct,
        userAnswer: userAnswer,
        expected: expected,
        explanation: itemMeta.explanation,
        detail: detail || "",
      });
      if (!sectionStats[partKey]) {
        sectionStats[partKey] = { part: partKey, earned: 0, maxPoints: 0, correctCount: 0, totalCount: 0 };
      }
      sectionStats[partKey].earned += earned;
      sectionStats[partKey].maxPoints += maxPoints;
      sectionStats[partKey].totalCount += 1;
      if (correct) {
        sectionStats[partKey].correctCount += 1;
      }
    }

    const p1Ans = ans.part1 || {};
    for (const pair of examData.parts.part1.pairs) {
      const userVal = p1Ans[pair.id] || "";
      const ok = userVal === pair.rightId;
      record("part1", pair, ok ? pair.points : 0, pair.points, ok, userVal, pair.rightId);
    }

    const p2Ans = ans.part2 || {};
    for (const psg of examData.parts.part2.passages) {
      for (const q of psg.items) {
        const userVal = p2Ans[q.id] || "";
        const ok = userVal === q.answer;
        record("part2", q, ok ? q.points : 0, q.points, ok, userVal, q.answer);
      }
    }

    const p3Ans = ans.part3 || {};
    for (const q of examData.parts.part3.items) {
      const userVal = p3Ans[q.id] || "";
      const ok = userVal === q.answer;
      record("part3", q, ok ? q.points : 0, q.points, ok, userVal, q.answer);
    }

    const p4Ans = ans.part4 || {};
    for (const q of examData.parts.part4.items) {
      const userVal = p4Ans[q.id] || "";
      const ok = userVal === q.answer;
      record("part4", q, ok ? q.points : 0, q.points, ok, userVal, q.answer);
    }

    const p5Ans = ans.part5 || {};
    for (const q of examData.parts.part5.items) {
      const userVal = p5Ans[q.id] || "";
      const normUser = normalizeText(userVal, Boolean(q.caseSensitive));
      const ok = q.accepted.some((acc) => normalizeText(acc, Boolean(q.caseSensitive)) === normUser);
      record("part5", q, ok ? q.points : 0, q.points, ok, userVal, q.accepted.join(" / "));
    }

    const p6Ans = ans.part6 || {};
    const p6Items = examData.parts.part6.items;
    const p6Strict = Boolean(examData.parts.part6.strictLine);
    const p6Results = {};
    if (p6Strict) {
      const pool = p6Items.map((q) => ({ id: q.id, q: q, taken: false }));
      const pending = [];
      for (const q of p6Items) {
        const entry = judgePart6(q, p6Ans[q.id], true);
        p6Results[q.id] = entry;
        if (!entry.complete) {
          continue;
        }
        const slot = pool.find((s) => !s.taken && judgePart6(s.q, p6Ans[q.id], true).ok);
        if (slot) {
          slot.taken = true;
          p6Results[q.id].ok = true;
          p6Results[q.id].matchedSlot = slot.id;
        } else {
          pending.push(q.id);
        }
      }
      for (const q of p6Items) {
        const entry = p6Results[q.id];
        if (entry.ok) {
          continue;
        }
        entry.ok = false;
        if (!entry.complete) {
          entry.detail = "Line not selected.";
        } else if (!entry.lineOk) {
          entry.detail = "Line " + entry.userLine + " is not a faulty line for this answer.";
        } else {
          entry.detail = "No unmatched item expects this operation and fix.";
        }
      }
    } else {
      for (const q of p6Items) {
        p6Results[q.id] = judgePart6(q, p6Ans[q.id], false);
        if (!p6Results[q.id].ok && !p6Results[q.id].lineOk) {
          p6Results[q.id].detail = "Line " + p6Results[q.id].userLine + " is not the faulty line.";
        }
      }
    }
    for (const q of p6Items) {
      const entry = p6Results[q.id];
      record("part6", q, entry.ok ? q.points : 0, q.points, entry.ok, entry.user, entry.expected, entry.detail);
    }

    const p7 = examData.parts.part7;
    let p7Res;
    if (p7.mode === "js-unit") {
      p7Res = gradeJsUnit(p7, ans.part7, { runJsUnit: opts.runJsUnit, timeoutMs: opts.jsTimeoutMs });
    } else if (p7.mode === "nl-rules") {
      p7Res = gradeNlRules(p7, ans.part7);
    } else {
      p7Res = gradeLean4(p7, ans.part7, opts.externalPart7 || null);
    }
    record("part7", p7, p7Res.earned, p7.points, p7Res.passed, ans.part7 || "", p7.referenceSolution, (p7Res.details || []).join(" "));
    const p7Item = items[items.length - 1];
    p7Item.pending = Boolean(p7Res.pending);
    p7Item.externalVerified = Boolean(p7Res.externalVerified);
    p7Item.stage = p7Res.stage || null;

    const totalEarned = Math.round(items.reduce((s, x) => s + x.earned, 0) * 100) / 100;
    const totalMax = Math.round(items.reduce((s, x) => s + x.maxPoints, 0) * 100) / 100;
    const accuracy = totalMax > 0 ? Math.round((totalEarned / totalMax) * 1000) / 10 : 0;

    const dimensions = {};
    for (const dim of DIMENSIONS) {
      const subset = items.filter((x) => x.dimension === dim);
      const e = subset.reduce((s, x) => s + x.earned, 0);
      const m = subset.reduce((s, x) => s + x.maxPoints, 0);
      dimensions[dim] = {
        dimension: dim,
        earned: Math.round(e * 100) / 100,
        maxPoints: Math.round(m * 100) / 100,
        accuracy: m > 0 ? Math.round((e / m) * 1000) / 10 : 0,
        itemCount: subset.length,
      };
    }

    const kpIndex = {};
    for (const kp of examData.knowledgePoints) {
      kpIndex[kp.id] = kp;
    }
    const kpStats = {};
    for (const it of items) {
      if (!kpStats[it.kp]) {
        const meta = kpIndex[it.kp] || { id: it.kp, name: it.kp, dimension: it.dimension, remediation: "" };
        kpStats[it.kp] = {
          kp: it.kp,
          name: meta.name,
          dimension: meta.dimension,
          remediation: meta.remediation,
          earned: 0,
          maxPoints: 0,
          missedItems: [],
        };
      }
      kpStats[it.kp].earned += it.earned;
      kpStats[it.kp].maxPoints += it.maxPoints;
      if (!it.correct) {
        kpStats[it.kp].missedItems.push(it.id);
      }
    }

    const weaknessMap = Object.values(kpStats)
      .filter((k) => k.missedItems.length > 0)
      .map((k) => ({
        kp: k.kp,
        name: k.name,
        dimension: k.dimension,
        accuracy: k.maxPoints > 0 ? Math.round((k.earned / k.maxPoints) * 1000) / 10 : 0,
        missedCount: k.missedItems.length,
        missedItems: k.missedItems,
        remediation: k.remediation,
      }))
      .sort((a, b) => a.accuracy - b.accuracy || b.missedCount - a.missedCount);

    const patterns = [];
    const receptiveEarned = (sectionStats.part2 ? sectionStats.part2.earned : 0) + (sectionStats.part4 ? sectionStats.part4.earned : 0);
    const receptiveMax = (sectionStats.part2 ? sectionStats.part2.maxPoints : 0) + (sectionStats.part4 ? sectionStats.part4.maxPoints : 0);
    const receptiveAcc = receptiveMax > 0 ? (receptiveEarned / receptiveMax) * 100 : 0;
    const productiveEarned = (sectionStats.part5 ? sectionStats.part5.earned : 0) + (sectionStats.part7 ? sectionStats.part7.earned : 0);
    const productiveMax = (sectionStats.part5 ? sectionStats.part5.maxPoints : 0) + (sectionStats.part7 ? sectionStats.part7.maxPoints : 0);
    const productiveAcc = productiveMax > 0 ? (productiveEarned / productiveMax) * 100 : 0;

    if (receptiveAcc >= 75 && productiveAcc < 60) {
      patterns.push("Receptive-productive gap: strong comprehension in Reading/Cloze, but weaker active construction in Grammar Fill-in/Part VII.");
    }
    if (dimensions.lexicon.accuracy < 65) {
      patterns.push("Lexical retrieval bottleneck: reinforce form-meaning mapping in Part I before timed passages.");
    }
    if (dimensions.discourse.accuracy < 65) {
      patterns.push("Discourse cohesion deficit: practice structural transitions and logical flow in Part III (7-Choose-5).");
    }
    const p6Acc = sectionStats.part6 && sectionStats.part6.maxPoints > 0
      ? (sectionStats.part6.earned / sectionStats.part6.maxPoints) * 100
      : 100;
    if (p6Acc < 60) {
      patterns.push("Monitor gap: low accuracy in Part VI Error Correction indicates weak self-monitoring under local constraints.");
    }
    if (patterns.length === 0 && accuracy >= 85) {
      patterns.push("Balanced mastery across all four linguistic dimensions; ready to increase i+1 difficulty.");
    }

    return {
      meta: {
        examId: examData.meta.id,
        title: examData.meta.title,
        domain: examData.meta.domain,
        elapsedSeconds: Number(opts.elapsedSeconds || 0),
        gradedAt: new Date().toISOString(),
      },
      summary: {
        earned: totalEarned,
        maxPoints: totalMax,
        accuracy: accuracy,
      },
      sections: Object.values(sectionStats).map((s) => ({
        part: s.part,
        earned: Math.round(s.earned * 100) / 100,
        maxPoints: Math.round(s.maxPoints * 100) / 100,
        accuracy: s.maxPoints > 0 ? Math.round((s.earned / s.maxPoints) * 1000) / 10 : 0,
        correctCount: s.correctCount,
        totalCount: s.totalCount,
      })),
      dimensions: dimensions,
      weaknessMap: weaknessMap,
      patterns: patterns,
      part7Detail: p7Res,
      items: items,
    };
  }

  function buildGoldenAnswers(examData) {
    const out = {
      part1: {},
      part2: {},
      part3: {},
      part4: {},
      part5: {},
      part6: {},
      part7: examData.parts.part7.referenceSolution,
    };
    for (const pair of examData.parts.part1.pairs) {
      out.part1[pair.id] = pair.rightId;
    }
    for (const psg of examData.parts.part2.passages) {
      for (const q of psg.items) {
        out.part2[q.id] = q.answer;
      }
    }
    for (const q of examData.parts.part3.items) {
      out.part3[q.id] = q.answer;
    }
    for (const q of examData.parts.part4.items) {
      out.part4[q.id] = q.answer;
    }
    for (const q of examData.parts.part5.items) {
      out.part5[q.id] = q.accepted[0];
    }
    for (const q of examData.parts.part6.items) {
      out.part6[q.id] = { line: q.line, op: q.op, fix: q.fix };
    }
    if (examData.parts.part7.mode === "lean4") {
      const qcAns = {};
      for (const qc of examData.parts.part7.quickChecks || []) {
        qcAns[qc.id] = qc.accepted[0];
      }
      out.part7 = {
        code: examData.parts.part7.referenceSolution,
        quickChecks: qcAns,
      };
    }
    return out;
  }

  function buildWrongAnswers(examData) {
    const out = {
      part1: {},
      part2: {},
      part3: {},
      part4: {},
      part5: {},
      part6: {},
      part7: examData.parts.part7.negativeSolution,
    };
    const rids = examData.parts.part1.pairs.map((p) => p.rightId);
    examData.parts.part1.pairs.forEach((pair, idx) => {
      out.part1[pair.id] = rids[(idx + 1) % rids.length];
    });
    for (const psg of examData.parts.part2.passages) {
      for (const q of psg.items) {
        const wrongKey = Object.keys(q.options).find((k) => k !== q.answer);
        out.part2[q.id] = wrongKey;
      }
    }
    const allP3 = examData.parts.part3.options.map((o) => o.id);
    for (const q of examData.parts.part3.items) {
      out.part3[q.id] = allP3.find((id) => id !== q.answer);
    }
    for (const q of examData.parts.part4.items) {
      out.part4[q.id] = Object.keys(q.options).find((k) => k !== q.answer);
    }
    for (const q of examData.parts.part5.items) {
      out.part5[q.id] = "__wrong_answer__";
    }
    for (const q of examData.parts.part6.items) {
      const wrongOp = ["add", "delete", "replace"].find((o) => o !== q.op);
      const otherLine = examData.parts.part6.lines.find((ln) => ln.line !== q.line);
      out.part6[q.id] = { line: otherLine ? otherLine.line : q.line, op: wrongOp, fix: "__wrong_fix__" };
    }
    if (examData.parts.part7.mode === "lean4") {
      const qcAns = {};
      for (const qc of examData.parts.part7.quickChecks || []) {
        qcAns[qc.id] = "__wrong__";
      }
      out.part7 = {
        code: examData.parts.part7.negativeSolution,
        quickChecks: qcAns,
      };
    }
    return out;
  }

  return {
    DIMENSIONS: DIMENSIONS,
    normalizeText: normalizeText,
    countWords: countWords,
    safeValue: safeValue,
    stripLeanComments: stripLeanComments,
    maskLeanStrings: maskLeanStrings,
    sha256Hex: sha256Hex,
    buildCheckSuffix: buildCheckSuffix,
    stripCheckSuffix: stripCheckSuffix,
    checkLeanStatic: checkLeanStatic,
    gradeJsUnit: gradeJsUnit,
    gradeNlRules: gradeNlRules,
    gradeLean4: gradeLean4,
    gradeExam: gradeExam,
    buildGoldenAnswers: buildGoldenAnswers,
    buildWrongAnswers: buildWrongAnswers,
  };
});
