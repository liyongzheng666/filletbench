#include "json_value.h"
#include <SmApiGeneral.h>
#include <SmConfig.h>
#include <SmApiBrep.h>
#include <SmApiQueries.h>
#include <SmBrep.h>
#include <SmContext.h>
#include <SmCopyBrepMap.h>
#include <SmFace.h>
#include <SmFaceuse.h>
#include <SmEdge.h>
#include <SmEdgeuse.h>
#include <SmRegion.h>
#include <SmVertex.h>
#include <SmCurve.h>
#include <SmBSplineCurve.h>
#include <SmSurface.h>
#include <SmPlane.h>
#include <SmCylinder.h>
#include <SmBSplineSurface.h>
#include <SmSphere.h>
#include <SmCone.h>
#include <SmTorus.h>
#include <SmPoly.h>
#include <SmPointClass.h>
#include <SmTol.h>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <unordered_map>
#include <set>
#include <queue>
#include <chrono>
#include <algorithm>
#include <cmath>
#include <stdexcept>

using P = SmPoint3d;
using V = SmVector3d;

static std::string run_dir;

static void save(const std::string& name, const Json& j) {
  std::ofstream f(run_dir + "/" + name);
  f << j.dump() << "\n";
  f.flush();
}

static void phase(const std::string& s) {
  Json j = Json::object();
  j["stage"] = s;
  save("phase.json", j);
  std::cout << "stage=" << s << std::endl;
}

static Json arr(std::initializer_list<double> xs) {
  Json j = Json::array();
  for (double x : xs) j.push(x);
  return j;
}

static Json xyz(const V& p) { return arr({p.x, p.y, p.z}); }
static double dist(const P& a, const P& b) {
  return std::sqrt((a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y) + (a.z - b.z) * (a.z - b.z));
}
static double dot(const V& a, const V& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
static double segdist(const P& p, const P& a, const P& b) {
  V d = b - a;
  double t = dot(p - a, d) / std::max(dot(d, d), 1e-30);
  t = std::max(0.0, std::min(1.0, t));
  return dist(p, a + d * t);
}

static std::vector<P> edgepoints(SmEdge* e, int count = 65) {
  std::vector<P> a;
  auto d = e->GetInterval();
  for (int i = 0; i < count; ++i) {
    P p;
    if (e->GetCurve() &&
        e->GetCurve()->EvaluatePoint(d.GetMin() + (d.GetMax() - d.GetMin()) * i / (count - 1.0), p) == SM_SUCCESS) {
      a.push_back(p);
    }
  }
  return a;
}

static Json pointarray(const std::vector<P>& a) {
  Json j = Json::array();
  for (auto& p : a) j.push(xyz(p));
  return j;
}

static Json inspect(SmBrep* s) {
  Json out = Json::object(), stats = Json::object(), geo = Json::object(), ea = Json::array();
  SmTArray<SmFace*> fs;
  SmTArray<SmEdge*> es;
  SmTArray<SmVertex*> vs;
  SmTArray<SmShell*> shells;
  SmTArray<SmRegion*> regions;
  s->GetFaces(fs);
  s->GetEdges(es);
  s->GetVertices(vs);
  s->GetShells(shells);
  s->GetRegions(regions);
  std::unordered_map<SmFace*, long> fi;
  for (long i = 0; i < fs.GetSize(); ++i) fi[fs[i]] = i;

  stats["valid"] = bool(s->AssertValid(nullptr, SM_LEVEL_2, SM_WALK));
  stats["manifold_solid"] = bool(s->IsManifoldSolid());
  stats["faces"] = fs.GetSize();
  stats["edges"] = es.GetSize();
  stats["vertices"] = vs.GetSize();
  stats["shells"] = shells.GetSize();
  long solids = -1, voids = -1;
  auto census = SmApiBrepMaterialCensus(s, solids, voids);
  stats["material_census_status"] = int(census);
  stats["material_regions"] = solids;
  stats["voids"] = voids;
  SmPoint3d mn, mx;
  auto bs = SmApiBrepBoundingBox(s, TRUE, mn, mx);
  stats["bbox_status"] = int(bs);
  if (bs == SM_SUCCESS) stats["bbox"] = arr({mn.x, mn.y, mn.z, mx.x, mx.y, mx.z});
  double vt = 0, et = 0;
  for (long i = 0; i < vs.GetSize(); ++i) vt = std::max(vt, SmTol::GetZoneTol3d(vs[i]).val);
  for (long i = 0; i < es.GetSize(); ++i) et = std::max(et, SmTol::GetZoneTol3d(es[i]).val);
  stats["max_vertex_tol"] = vt;
  stats["max_edge_tol"] = et;

  double area = 0;
  bool area_ok = true;
  for (long i = 0; i < fs.GetSize(); ++i) {
    auto* f = fs[i];
    SmExtent3d b;
    auto bst = f->CalculateTightBoundingBox(b);
    double est = 1.0;
    if (bst == SM_SUCCESS) {
      auto a = b.GetMin(), z = b.GetMax();
      est = 2.0 * ((z.x - a.x) * (z.y - a.y) + (z.x - a.x) * (z.z - a.z) + (z.y - a.y) * (z.z - a.z));
    }
    double ar = 0, vo = 0;
    SmTArray<V> moments;
    auto pr = f->ComputePreciseProperties(SM_OT_SAME, 1e-9, bst == SM_SUCCESS ? b.GetMid() : P(0, 0, 0),
                                          std::max(est, 1e-12), 0.0, ar, vo, moments);
    if (pr == SM_SUCCESS) area += std::abs(ar);
    else area_ok = false;
  }
  stats["area"] = area_ok ? Json(area) : Json();
  if (s->IsManifoldSolid()) {
    double ar = 0, vo = 0, mass = 0;
    SmTArray<V> moments;
    moments.SetSize(8);
    SmMassPropertyBehavior behavior(1.0);
    auto st = s->ComputePreciseProperties(1e-9, P(0, 0, 0), behavior, ar, vo, mass, moments);
    stats["volume_status"] = int(st);
    stats["volume"] = st == SM_SUCCESS ? Json(vo) : Json();
  } else {
    stats["volume"] = solids == 0 ? Json(0.0) : Json();
    stats["volume_status"] = solids == 0 ? "not_applicable_open_sheet" : "unverified_nonmanifold";
  }

  for (long i = 0; i < es.GetSize(); ++i) {
    auto* e = es[i];
    Json je = Json::object();
    je["id"] = i;
    je["points"] = pointarray(edgepoints(e));
    ea.push(je);
  }
  geo["edges"] = ea;
  out["native_stats"] = stats;
  out["geometry"] = geo;
  return out;
}

static Json tessellate(SmBrep* s) {
  Json j = Json::object(), verts = Json::array(), triangles = Json::array(), owners = Json::array();
  SmTArray<SmFace*> fs;
  s->GetFaces(fs);
  std::unordered_map<SmFace*, long> original_ids;
  for (long i = 0; i < fs.GetSize(); ++i) original_ids[fs[i]] = i;
  SmCopyBrepMap map;
  std::unique_ptr<SmBrep> cp(new (*s->GetContext()) SmBrep(*s, &map, nullptr, TRUE, FALSE));
  SmPolyBrep* mesh = nullptr;
  SmTessellationParams par;
  par.dChordHeightTol = 0.003;
  par.dCurveAngleTolDeg = 7;
  par.dSurfaceAngleTolDeg = 7;
  SmTessellationReport report;
  auto st = SmApiTessellate(cp.get(), mesh, par, FALSE, nullptr, &report);
  j["status"] = int(st);
  if (st != SM_SUCCESS || !mesh) return j;
  std::unique_ptr<SmPolyBrep> m(mesh);
  SmTArray<SmPolyVertex*> vs;
  SmTArray<SmPolyFace*> pfs;
  mesh->GetPolyVertices(vs);
  mesh->GetPolyFaces(pfs);
  std::unordered_map<SmPolyVertex*, long> ids;
  for (long i = 0; i < vs.GetSize(); ++i) {
    ids[vs[i]] = i;
    verts.push(xyz(vs[i]->GetPoint()));
  }
  bool mapped = true;
  for (long i = 0; i < pfs.GetSize(); ++i) {
    SmTArray<SmPolyEdge*> es;
    auto* loop = pfs[i]->GetOuterPolyLoop();
    if (!loop) { mapped = false; continue; }
    loop->GetPolyEdges(es);
    if (es.GetSize() != 3) { mapped = false; continue; }
    Json tri = Json::array();
    for (int k = 0; k < 3; ++k) tri.push(ids.at(es[k]->GetStartPolyVertex()));
    triangles.push(tri);
    long id = -1;
    if (auto* copy_face = pfs[i]->GetOriginalFace()) {
      auto* orig = static_cast<SmFace*>(map.GetAt(copy_face));
      auto at = original_ids.find(orig);
      if (at != original_ids.end()) id = at->second;
    }
    if (id < 0) mapped = false;
    owners.push(id);
  }
  j["vertices"] = verts;
  j["triangles"] = triangles;
  j["triangle_face_ids"] = owners;
  j["face_mapping_verified"] = mapped;
  return j;
}

static SmStatus persist(SmBrep* s, const std::string& name) {
  return s->WriteToFile((run_dir + "/" + name).c_str(), SM_ASCII, TRUE, FALSE, 0.0);
}

static SmEdge* select_segment_edge(SmBrep* s, const P& a, const P& b, const P& anchor, bool require_full, Json& report) {
  SmTArray<SmEdge*> edges;
  s->GetEdges(edges);
  std::vector<SmEdge*> hits;
  Json cands = Json::array();
  for (long i = 0; i < edges.GetSize(); ++i) {
    auto* e = edges[i];
    if (!e->GetCurve() || e->IsSeam()) continue;
    auto pts = edgepoints(e, 33);
    if (pts.size() < 2) continue;
    double max_dev = 0.0;
    for (auto& p : pts) max_dev = std::max(max_dev, segdist(p, a, b));
    if (max_dev > 1e-4) continue;
    double len = 0.0;
    if (e->GetCurve()->Length(e->GetInterval(), 1e-9, len) != SM_SUCCESS || len < 5.0) continue;
    double d_anchor = std::min(dist(pts.front(), anchor), dist(pts.back(), anchor));
    if (d_anchor > 1e-4) continue;
    if (require_full) {
      double full_len = dist(a, b);
      if (std::abs(len - full_len) > 1e-3) continue;
    }
    Json c = Json::object();
    c["edge_id"] = i;
    c["length_mm"] = len;
    c["max_seg_dev_mm"] = max_dev;
    c["anchor_dist_mm"] = d_anchor;
    cands.push(c);
    hits.push_back(e);
  }
  report = Json::object();
  report["candidates"] = cands;
  report["selected_count"] = long(hits.size());
  report["passed"] = (hits.size() == 1);
  return hits.size() == 1 ? hits[0] : nullptr;
}

int main(int argc, char** argv) {
  if (argc != 2) {
    std::cerr << "usage: sequential_runner config.tokens\n";
    return 2;
  }
  Json execution = Json::object();
  std::unique_ptr<SmBrep> s;
  try {
    std::ifstream in(argv[1]);
    std::string tok, input_smb;
    double radius = 0.0;
    P a1, b1, anchor1, a2, b2, anchor2;
    in >> tok >> std::quoted(run_dir);
    if (tok != "RUN_DIR") throw std::runtime_error("bad RUN_DIR");
    in >> tok >> std::quoted(input_smb);
    if (tok != "INPUT") throw std::runtime_error("bad INPUT");
    in >> tok >> radius;
    if (tok != "RADIUS") throw std::runtime_error("bad RADIUS");
    in >> tok >> a1.x >> a1.y >> a1.z >> b1.x >> b1.y >> b1.z >> anchor1.x >> anchor1.y >> anchor1.z;
    if (tok != "STEP1") throw std::runtime_error("bad STEP1");
    in >> tok >> a2.x >> a2.y >> a2.z >> b2.x >> b2.y >> b2.z >> anchor2.x >> anchor2.y >> anchor2.z;
    if (tok != "STEP2") throw std::runtime_error("bad STEP2");

    execution["engine_version"] = SM_VERSION_STRING;
    execution["radius_mm"] = radius;
    execution["native_api"] = "SmApiFilletEdges (2-step sequential)";
    execution["native_call_started"] = false;
    execution["full_functional_pass_claimed"] = false;

    phase("initialize");
    SmApiCreateContext();
    auto* ctx = SmApiGetOrCreateContext();
    s.reset(new (*ctx) SmBrep());
    auto rs = s->ReadFromFile(*ctx, input_smb.c_str(), SM_ASCII, FALSE);
    execution["input_read_status"] = int(rs);
    if (rs != SM_SUCCESS) throw std::runtime_error("input SMB read failed");

    phase("persist_before");
    persist(s.get(), "before.smb");
    Json before = inspect(s.get());
    save("before.json", before);

    Json steps = Json::array();

    phase("step1_select");
    Json sel1_rep;
    SmEdge* e1 = select_segment_edge(s.get(), a1, b1, anchor1, true, sel1_rep);
    if (!e1) {
      save("selection.json", sel1_rep);
      throw std::runtime_error("step 1 edge selection failed");
    }
    phase("step1_fillet");
    execution["native_call_started"] = true;
    SmTArray<SmEdge*> arr1;
    arr1.Add(e1);
    auto t0 = std::chrono::steady_clock::now();
    SmApiStatus st1 = SmApiFilletEdges(s.get(), arr1, radius, 1, 1, 1.0);
    double ms1 = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
    Json step1 = Json::object();
    step1["step"] = 1;
    step1["selection"] = sel1_rep;
    step1["api_status"] = int(st1);
    step1["api_success"] = (st1 == SM_SUCCESS);
    step1["operation_ms"] = ms1;
    steps.push(step1);

    SmApiStatus st2 = SM_ERR;
    bool step2_called = false;
    if (st1 == SM_SUCCESS) {
      phase("step2_select");
      Json sel2_rep;
      SmEdge* e2 = select_segment_edge(s.get(), a2, b2, anchor2, false, sel2_rep);
      Json step2 = Json::object();
      step2["step"] = 2;
      step2["selection"] = sel2_rep;
      if (e2) {
        phase("step2_fillet");
        step2_called = true;
        SmTArray<SmEdge*> arr2;
        arr2.Add(e2);
        auto t1 = std::chrono::steady_clock::now();
        st2 = SmApiFilletEdges(s.get(), arr2, radius, 1, 1, 1.0);
        double ms2 = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t1).count();
        step2["api_status"] = int(st2);
        step2["api_success"] = (st2 == SM_SUCCESS);
        step2["operation_ms"] = ms2;
      } else {
        step2["api_status"] = -1;
        step2["api_success"] = false;
        step2["error"] = "step 2 remaining edge selection failed";
      }
      steps.push(step2);
    }

    bool all_ok = (st1 == SM_SUCCESS && step2_called && st2 == SM_SUCCESS);
    execution["steps"] = steps;
    execution["native_api_raw_status"] = int(step2_called ? st2 : st1);
    execution["native_api_success"] = all_ok;
    execution["selection_passed"] = true;
    save("selection.json", steps);

    phase("persist_result");
    persist(s.get(), "result.smb");
    Json result = inspect(s.get());
    save("result.json", result);

    phase("native_readback");
    std::unique_ptr<SmBrep> r(new (*ctx) SmBrep());
    auto rd = r->ReadFromFile(*ctx, (run_dir + "/result.smb").c_str(), SM_ASCII, FALSE);
    execution["result_readback_raw_status"] = int(rd);
    if (rd == SM_SUCCESS) {
      save("readback.json", inspect(r.get()));
    }
    save("execution.json", execution);

    phase("mesh_before");
    std::unique_ptr<SmBrep> b(new (*ctx) SmBrep());
    if (b->ReadFromFile(*ctx, (run_dir + "/before.smb").c_str(), SM_ASCII, FALSE) == SM_SUCCESS) {
      save("before.mesh.json", tessellate(b.get()));
    }
    phase("mesh_result");
    save("result.mesh.json", tessellate(s.get()));
    if (rd == SM_SUCCESS) {
      phase("mesh_readback");
      save("readback.mesh.json", tessellate(r.get()));
    }
    phase("complete");
    return all_ok ? 0 : 10;
  } catch (const std::exception& e) {
    execution["error"] = e.what();
    save("execution.json", execution);
    phase("failed");
    std::cerr << e.what() << std::endl;
    return 1;
  }
}
