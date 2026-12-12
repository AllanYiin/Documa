import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";

export function createRuleWorkspaceHost(workspace, { seedFile } = {}) {
  const jobs = new Map();

  function publicJob(job) {
    if (!job) throw new Error("查無這個工作");
    const { controller, ...status } = job;
    return status;
  }

  function start(kind, execute) {
    for (const [id, job] of jobs) {
      if (jobs.size < 16) break;
      if (job.status !== "running") jobs.delete(id);
    }
    const id = randomUUID();
    const controller = new AbortController();
    const job = { id, kind, status: "running", progress: null, controller };
    jobs.set(id, job);
    Promise.resolve().then(() => execute(controller.signal, (progress) => {
      job.progress = progress;
    })).then((result) => {
      job.result = result;
      job.status = "complete";
    }, (error) => {
      job.error = error.message;
      job.status = controller.signal.aborted ? "cancelled" : "failed";
    });
    return publicJob(job);
  }

  return async (action, data = {}) => {
    switch (action) {
      case "status": return { ...await workspace.status(),
        runningJob: [...jobs.values()].find((job) => job.status === "running")?.id ?? null };
      case "open": {
        try {
          return await workspace.editingDictionary();
        } catch (error) {
          if (error.code !== "ENOENT") throw error;
          if (!seedFile) return null;
          try {
            await workspace.importMaster(await readFile(seedFile, "utf8"));
          } catch (seedError) {
            if (seedError.code === "ENOENT") return null;
            if (seedError.status !== 409) throw seedError;
          }
          return workspace.editingDictionary();
        }
      }
      case "import": return workspace.importMaster(data.text);
      case "saveVisible": return workspace.saveVisible(data);
      case "visible": return workspace.visibleDictionary(data.expectedActive);
      case "rules": return workspace.rulesDraft();
      case "saveRules": return workspace.saveRulesDraft(data);
      case "discardRules": return workspace.discardRulesDraft(data);
      case "preview": return workspace.preview({ text: data.text, lexicon: data.lexicon });
      case "units": return workspace.unitSettings();
      case "saveUnits": return start("units", (signal, progress) => workspace.saveUnits({ ...data, signal, progress }));
      case "scan": return start("scan", (signal, progress) => workspace.scan({
        documents: data.documents, useCorpus: data.useCorpus, signal, progress
      }));
      case "report": return workspace.getScan(data.id);
      case "evidence": return workspace.scanEvidence(data.id, data.rowId);
      case "review": return workspace.review(data.id, data.approvals);
      case "build": return start("build", (signal, progress) => workspace.build(data.id, {
        reviewId: data.reviewId, retrain: data.retrain === true, signal, progress
      }));
      case "job": return publicJob(jobs.get(data.id));
      case "cancel": {
        const job = jobs.get(data.id);
        if (job?.status === "running") job.controller.abort(new Error("工作已取消"));
        return publicJob(job);
      }
      case "activate": return workspace.activate(data.id, data.expectedActive);
      case "rollback": return workspace.rollback(data.id, data.expectedActive);
      case "versions": return workspace.versions();
      case "recover": return workspace.recover(data.job);
      default: throw new Error("未知工作台操作");
    }
  };
}

export async function serveRuleWorkspace(request, response, url, run) {
  const answer = (status, payload) => {
    response.writeHead(status, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" });
    response.end(JSON.stringify(payload));
  };
  if (request.method !== "POST" || request.headers.origin !== url.origin ||
      !["localhost", "127.0.0.1"].includes(url.hostname) ||
      !request.headers["content-type"]?.startsWith("application/json")) {
    answer(403, { error: "只接受本機 Studio 的工作台請求" });
    return;
  }
  const chunks = [];
  let total = 0;
  try {
    for await (const chunk of request) {
      total += chunk.length;
      if (total > 64 * 1024 * 1024) {
        answer(413, { error: "請求超過 64 MB" });
        return;
      }
      chunks.push(chunk);
    }
    const { action, data } = JSON.parse(Buffer.concat(chunks).toString("utf8"));
    answer(200, await run(action, data));
  } catch (error) {
    answer(error.status || 400, { error: error.message });
  }
}
