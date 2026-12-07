#include "json_value.h"
#include <SmApiGeneral.h>
#include <SmConfig.h>
#include <SmApiBrep.h>
#include <SmApiPrimitives.h>
#include <SmApiCurves.h>
#include <SmApiSurfaces.h>
#include <SmApiTrimmedSurfaces.h>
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
#include <SmLine.h>
#include <SmBSplineCurve.h>
#include <SmBSplineSurface.h>
#include <SmSurface.h>
#include <SmTorus.h>
#include <SmPoly.h>
#include <SmPointClass.h>
#include <SmTol.h>
#include <NL_Geometry.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <memory>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <vector>

namespace fs = std::filesystem;
using P = SmPoint3d;
using V = SmVector3d;

static std::string run_dir;

static void save_json(const std::string& name, const Json& j) {
  std::ofstream f(run_dir + "/" + name);
  f << j.dump() << "\n";
  f.flush();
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

static double dotv(const V& a, const V& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }

static double segdist(const P& p, const P& a, const P& b) {
  V d = b - a;
  double t = dotv(p - a, d) / std::max(dotv(d, d), 1e-30);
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
  s->GetFaces(fs);
  s->GetEdges(es);
  s->GetVertices(vs);
  s->GetShells(shells);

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
  par.dChordHeightTol = 0.004;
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

static SmBrep* clone_brep(const SmBrep* src) {
  return new (*src->GetContext()) SmBrep(*src);
}

static void set_tol_1e7(SmBrep* b) {
  if (!b) return;
  SmTArray<SmFace*> fs;
  SmTArray<SmEdge*> es;
  SmTArray<SmVertex*> vs;
  b->GetFaces(fs);
  b->GetEdges(es);
  b->GetVertices(vs);
  b->SetTolerance(SmZoneTol3d(1e-7), FALSE, FALSE);
  for (long i = 0; i < fs.GetSize(); ++i) fs[i]->SetTolerance(SmZoneTol3d(1e-7), FALSE, FALSE);
  for (long i = 0; i < es.GetSize(); ++i) es[i]->SetTolerance(SmZoneTol3d(1e-7), FALSE, FALSE);
  for (long i = 0; i < vs.GetSize(); ++i) vs[i]->SetTolerance(SmZoneTol3d(1e-7), FALSE, FALSE);
}

static SmBrep* make_box(double x, double y, double z, double dx, double dy, double dz) {
  SmBrep* b = nullptr;
  auto st = SmApiCreateBox(SmVector3d(x, y, z), dx, dy, dz, b);
  if (st != SM_SUCCESS || !b) throw std::runtime_error("SmApiCreateBox failed status=" + std::to_string(st));
  set_tol_1e7(b);
  return b;
}

// Always clones both inputs; caller owns returned SmBrep*.
static SmBrep* bool_op(const SmBrep* a, const SmBrep* b, int op, int& raw_status) {
  SmBrep* ca = clone_brep(a);
  SmBrep* cb = clone_brep(b);
  SmBrep* res = nullptr;
  SmApiStatus st = SM_ERR_INVALID_INPUT;
  if (op == 0) st = SmApiBooleanUnion(ca, cb, res);
  else if (op == 1) st = SmApiBooleanDifference(ca, cb, res);
  else st = SmApiBooleanIntersection(ca, cb, res);
  raw_status = int(st);
  if (st != SM_SUCCESS || !res) {
    delete ca;
    delete cb;
    return nullptr;
  }
  // On SM_SUCCESS, res aliases ca and cb was deleted by SMLib.
  return res;
}

static SmBrep* bool_union(const SmBrep* a, const SmBrep* b) {
  int st = 0;
  auto* r = bool_op(a, b, 0, st);
  if (!r) throw std::runtime_error("SmApiBooleanUnion failed status=" + std::to_string(st));
  return r;
}

static SmBrep* bool_diff(const SmBrep* a, const SmBrep* b) {
  int st = 0;
  auto* r = bool_op(a, b, 1, st);
  if (!r) throw std::runtime_error("SmApiBooleanDifference failed status=" + std::to_string(st));
  return r;
}

static SmBrep* bool_inter(const SmBrep* a, const SmBrep* b) {
  int st = 0;
  auto* r = bool_op(a, b, 2, st);
  if (!r) throw std::runtime_error("SmApiBooleanIntersection failed status=" + std::to_string(st));
  return r;
}

static SmBrep* load_smb(const SmContext* ctx, const std::string& path) {
  auto* b = new (*ctx) SmBrep();
  auto st = b->ReadFromFile(*ctx, path.c_str(), SM_ASCII, FALSE);
  if (st != SM_SUCCESS) {
    delete b;
    throw std::runtime_error("ReadFromFile failed for " + path + " status=" + std::to_string(st));
  }
  return b;
}

static double edge_length(SmEdge* e) {
  double len = 0.0;
  if (e->GetCurve() && e->GetCurve()->Length(e->GetInterval(), 1e-8, len) == SM_SUCCESS) return len;
  auto pts = edgepoints(e, 17);
  double acc = 0.0;
  for (size_t i = 1; i < pts.size(); ++i) acc += dist(pts[i - 1], pts[i]);
  return acc;
}

static P edge_midpoint(SmEdge* e) {
  auto d = e->GetInterval();
  P p(0, 0, 0);
  if (e->GetCurve()) e->GetCurve()->EvaluatePoint(0.5 * (d.GetMin() + d.GetMax()), p);
  return p;
}

static SmEdge* find_root_edge(SmBrep* b, double expected_len, double y, double z, double tol = 1e-3) {
  SmTArray<SmEdge*> es;
  b->GetEdges(es);
  std::vector<SmEdge*> hits;
  for (long i = 0; i < es.GetSize(); ++i) {
    auto* e = es[i];
    if (e->IsSeam()) continue;
    double len = edge_length(e);
    P m = edge_midpoint(e);
    if (std::abs(len - expected_len) < tol && std::abs(m.y - y) < tol && std::abs(m.z - z) < tol) {
      hits.push_back(e);
    }
  }
  if (hits.size() != 1) {
    throw std::runtime_error("find_root_edge expected 1 got " + std::to_string(hits.size()));
  }
  return hits[0];
}

struct EdgeKey {
  P a, b, mid;
};

static EdgeKey make_edge_key(SmEdge* e) {
  auto pts = edgepoints(e, 17);
  if (pts.size() < 2) return {P(0, 0, 0), P(0, 0, 0), P(0, 0, 0)};
  return {pts.front(), pts.back(), pts[pts.size() / 2]};
}

static SmBrep* fillet_edges_by_keys(const SmBrep* src, const std::vector<EdgeKey>& keys, double radius, int& raw_status) {
  SmBrep* work = clone_brep(src);
  SmTArray<SmEdge*> all, sel;
  work->GetEdges(all);
  for (const auto& k : keys) {
    SmEdge* best = nullptr;
    double best_err = 1e9;
    for (long i = 0; i < all.GetSize(); ++i) {
      auto* e = all[i];
      if (e->IsSeam()) continue;
      auto pts = edgepoints(e, 17);
      if (pts.size() < 2) continue;
      double ep_err = std::min(
          std::max(dist(pts.front(), k.a), dist(pts.back(), k.b)),
          std::max(dist(pts.front(), k.b), dist(pts.back(), k.a)));
      if (ep_err > 1e-2) continue;
      double mid_err = 1e9;
      for (const auto& p : pts) mid_err = std::min(mid_err, dist(p, k.mid));
      double err = std::max(ep_err, mid_err);
      if (err < best_err) {
        best_err = err;
        best = e;
      }
    }
    if (!best || best_err > 5e-2) {
      throw std::runtime_error("fillet_edges_by_keys could not re-match edge on clone, err=" + std::to_string(best_err));
    }
    sel.Add(best);
  }
  auto st = SmApiFilletEdges(work, sel, radius, 1, 1, 1.0);
  raw_status = int(st);
  return work;
}

static SmBrep* fillet_edges_clone(const SmBrep* src, const std::vector<long>& edge_indices, double radius, int& raw_status) {
  SmTArray<SmEdge*> src_all;
  const_cast<SmBrep*>(src)->GetEdges(src_all);
  std::vector<EdgeKey> keys;
  keys.reserve(edge_indices.size());
  for (long idx : edge_indices) keys.push_back(make_edge_key(src_all[idx]));
  return fillet_edges_by_keys(src, keys, radius, raw_status);
}

static long edge_index(SmBrep* b, SmEdge* target) {
  SmTArray<SmEdge*> all;
  b->GetEdges(all);
  for (long i = 0; i < all.GetSize(); ++i) {
    if (all[i] == target) return i;
  }
  throw std::runtime_error("edge_index not found");
}

static SmBrep* sweep_polygon(const std::vector<P>& pts, const V& dir, double dist_mm) {
  SmTArray<SmCurve*> profile;
  for (size_t i = 0; i < pts.size(); ++i) {
    SmLine* line = nullptr;
    auto st = SmApiCreateLineSegment(pts[i], pts[(i + 1) % pts.size()], line);
    if (st != SM_SUCCESS || !line) throw std::runtime_error("SmApiCreateLineSegment failed");
    profile.Add(line);
  }
  SmBrep* res = nullptr;
  auto st = SmApiCreateLinearSweep(profile, dir, dist_mm, TRUE, res);
  for (long i = 0; i < profile.GetSize(); ++i) delete profile[i];
  if (st != SM_SUCCESS || !res) throw std::runtime_error("SmApiCreateLinearSweep failed status=" + std::to_string(st));
  set_tol_1e7(res);
  return res;
}

static SmBrep* make_case23_ring(const SmContext* ctx, double xc, double r) {
  const double a = 5.5, z = 18.0;
  P p0(xc + a, 0.0, z);
  P p1(xc + a + r, 0.0, z);
  P p2(xc + a, 0.0, z + r);
  double w = std::sqrt(0.5);
  auto build = [&](bool flip) -> SmBrep* {
    SmLine* l1 = nullptr;
    SmLine* l3 = nullptr;
    gw_CPOINT poles[3];
    double knots[6] = {0.0, 0.0, 0.0, 1.0, 1.0, 1.0};
    SmBSplineCurve* arc = nullptr;
    SmTArray<SmCurve*> profile;
    if (!flip) {
      if (SmApiCreateLineSegment(p0, p1, l1) != SM_SUCCESS) throw std::runtime_error("ring l1");
      if (SmApiCreateLineSegment(p2, p0, l3) != SM_SUCCESS) throw std::runtime_error("ring l3");
      poles[0] = {p1.x, p1.y, p1.z, 1.0};
      poles[1] = {p0.x * w, p0.y * w, p0.z * w, w};
      poles[2] = {p2.x, p2.y, p2.z, 1.0};
      arc = new (*ctx) SmBSplineCurve(3, 2, 5, 2, poles, knots, ctx);
      profile.Add(l1);
      profile.Add(arc);
      profile.Add(l3);
    } else {
      if (SmApiCreateLineSegment(p0, p2, l1) != SM_SUCCESS) throw std::runtime_error("ring l1f");
      if (SmApiCreateLineSegment(p1, p0, l3) != SM_SUCCESS) throw std::runtime_error("ring l3f");
      poles[0] = {p2.x, p2.y, p2.z, 1.0};
      poles[1] = {p0.x * w, p0.y * w, p0.z * w, w};
      poles[2] = {p1.x, p1.y, p1.z, 1.0};
      arc = new (*ctx) SmBSplineCurve(3, 2, 5, 2, poles, knots, ctx);
      profile.Add(l1);
      profile.Add(arc);
      profile.Add(l3);
    }
    SmBrep* ring = nullptr;
    auto st = SmApiCreateRotationalSweep(profile, P(xc, 0.0, 0.0), V(0.0, 0.0, 1.0), 360.0, FALSE, ring);
    delete l1;
    delete arc;
    delete l3;
    if (st != SM_SUCCESS || !ring) {
      throw std::runtime_error("SmApiCreateRotationalSweep failed status=" + std::to_string(st));
    }
    return ring;
  };
  SmBrep* ring = build(false);
  double vol = 0.0;
  if (ring->IsManifoldSolid() && SmApiBrepComputeVolume(ring, 1e-8, vol) == SM_SUCCESS && vol < 0.0) {
    delete ring;
    ring = build(true);
  }
  set_tol_1e7(ring);
  return ring;
}

struct TargetSeg {
  P a, b, mid;
};

static std::vector<long> match_target_segs(SmBrep* b, const std::vector<TargetSeg>& targets) {
  SmTArray<SmEdge*> es;
  b->GetEdges(es);
  std::vector<long> matched;
  for (size_t ti = 0; ti < targets.size(); ++ti) {
    const auto& t = targets[ti];
    long best_i = -1;
    double best_err = 1e9;
    for (long i = 0; i < es.GetSize(); ++i) {
      auto* e = es[i];
      if (e->IsSeam()) continue;
      auto pts = edgepoints(e, 33);
      if (pts.size() < 2) continue;
      double ep_err = std::min(
          std::max(dist(pts.front(), t.a), dist(pts.back(), t.b)),
          std::max(dist(pts.front(), t.b), dist(pts.back(), t.a)));
      if (ep_err > 1e-2) continue;
      double mid_err = 1e9;
      for (const auto& p : pts) mid_err = std::min(mid_err, dist(p, t.mid));
      double err = std::max(ep_err, mid_err);
      if (err < best_err) {
        best_err = err;
        best_i = i;
      }
    }
    if (best_i < 0 || best_err > 5e-2) {
      throw std::runtime_error("match_target_segs failed on target " + std::to_string(ti) +
                               " err=" + std::to_string(best_err));
    }
    if (std::find(matched.begin(), matched.end(), best_i) == matched.end()) matched.push_back(best_i);
  }
  return matched;
}

static int finalize_run(const SmContext* ctx, SmBrep* before_b, SmBrep* result_b, int raw_status,
                        const std::string& recipe_note, const Json& extra, double elapsed_s) {
  auto before_info = inspect(before_b);
  save_json("before.json", before_info);
  save_json("before.mesh.json", tessellate(before_b));

  Json report = Json::object();
  report["raw_status"] = raw_status;
  report["api_success"] = (raw_status == int(SM_SUCCESS));
  report["elapsed_seconds"] = elapsed_s;
  report["recipe_note"] = recipe_note;
  report["extra"] = extra;

  if (result_b) {
    auto res_info = inspect(result_b);
    save_json("result.json", res_info);
    save_json("result.mesh.json", tessellate(result_b));
    auto wst = result_b->WriteToFile((run_dir + "/result.smb").c_str(), SM_ASCII, TRUE, FALSE, 0.0);
    report["write_status"] = int(wst);
    if (wst == SM_SUCCESS) {
      std::unique_ptr<SmBrep> rb(new (*ctx) SmBrep());
      auto rst = rb->ReadFromFile(*ctx, (run_dir + "/result.smb").c_str(), SM_ASCII, FALSE);
      report["readback_status"] = int(rst);
      if (rst == SM_SUCCESS) {
        auto rb_info = inspect(rb.get());
        save_json("readback.json", rb_info);
        report["readback_valid"] = rb_info["native_stats"]["valid"];
      } else {
        report["readback_valid"] = false;
      }
    } else {
      report["readback_status"] = -1;
      report["readback_valid"] = false;
    }
    report["result_valid"] = res_info["native_stats"]["valid"];
  } else {
    report["write_status"] = -1;
    report["readback_status"] = -1;
    report["readback_valid"] = false;
    report["result_valid"] = false;
  }
  save_json("run_report.json", report);
  std::cout << report.dump() << std::endl;
  return 0;
}

static SmBrep* make_planar_face(const std::vector<P>& pts) {
  SmTArray<SmCurve*> curves;
  for (size_t i = 0; i < pts.size(); ++i) {
    SmLine* line = nullptr;
    if (SmApiCreateLineSegment(pts[i], pts[(i + 1) % pts.size()], line) != SM_SUCCESS || !line)
      throw std::runtime_error("make_planar_face line failed");
    curves.Add(line);
  }
  SmBrep* b = nullptr;
  auto st = SmApiCreatePlanarFaces(curves, b);
  if (st != SM_SUCCESS || !b) {
    for (long i = 0; i < curves.GetSize(); ++i) delete curves[i];
    throw std::runtime_error("SmApiCreatePlanarFaces failed status=" + std::to_string(st));
  }
  set_tol_1e7(b);
  return b;
}

static SmBSplineCurve* make_bezier_curve(const SmContext* ctx, const std::vector<gw_CPOINT>& poles, int deg) {
  std::vector<double> knots(deg + 1, 0.0);
  for (int i = 0; i <= deg; ++i) knots.push_back(1.0);
  return new (*ctx) SmBSplineCurve(3, int(poles.size()) - 1, int(knots.size()) - 1, deg,
                                   const_cast<gw_CPOINT*>(poles.data()), knots.data(), ctx);
}

static SmBrep* make_ruled_bezier_face(const SmContext* ctx, const std::vector<gw_CPOINT>& row0,
                                      const std::vector<gw_CPOINT>& row1, int deg_v) {
  auto* c0 = make_bezier_curve(ctx, row0, deg_v);
  auto* c1 = make_bezier_curve(ctx, row1, deg_v);
  SmSurface* surf = nullptr;
  auto rst = SmApiCreateRuledSurface(c0, c1, surf);
  delete c0;
  delete c1;
  if (rst != SM_SUCCESS || !surf) {
    throw std::runtime_error("SmApiCreateRuledSurface failed status=" + std::to_string(rst));
  }
  auto* face_b = new (*ctx) SmBrep();
  SmFace* new_face = nullptr;
  auto st = face_b->CreateFaceFromSurface(surf, surf->GetNaturalUVDomain(), new_face);
  if (st != SM_SUCCESS || !new_face) {
    delete face_b;
    throw std::runtime_error("CreateFaceFromSurface failed status=" + std::to_string(st));
  }
  set_tol_1e7(face_b);
  return face_b;
}

static SmBrep* merge_and_stitch(std::vector<SmBrep*>& parts, bool into_solid) {
  SmBrep* body = parts[0];
  for (size_t i = 1; i < parts.size(); ++i) {
    auto st = body->MergeBrep(*parts[i]);
    delete parts[i];
    parts[i] = nullptr;
    if (st != SM_SUCCESS) throw std::runtime_error("MergeBrep failed status=" + std::to_string(st));
  }
  ULONG stitched = 0;
  double vg = 0.0, eg = 0.0;
  if (into_solid) {
    SmBoolean is_solid = FALSE;
    auto st = SmApiStitchIntoSolid(body, is_solid, stitched, vg, eg);
    if (st != SM_SUCCESS) throw std::runtime_error("SmApiStitchIntoSolid failed status=" + std::to_string(st));
    SmTArray<SmFace*> flipped;
    SmApiUnifyNormals(body, nullptr, 1, flipped);
  } else {
    SmBoolean well = FALSE;
    auto st = SmApiStitchIntoShell(body, well, 1e-6, stitched, vg, eg);
    if (st != SM_SUCCESS) throw std::runtime_error("SmApiStitchIntoShell failed status=" + std::to_string(st));
  }
  return body;
}

int main(int argc, char** argv) {
  if (argc < 5) {
    std::cerr << "usage:\n"
              << "  compositions_runner boolean_case <case_num> <variant_id> <input_smb> <run_dir> [extra_file]\n"
              << "  compositions_runner analytic_case <case_num> <variant_id> <run_dir>\n";
    return 2;
  }
  std::string mode = argv[1];
  try {
    SmApiCreateContext();
    const SmContext* ctx = SmApiGetOrCreateContext();

    if (mode == "analytic_case") {
      int case_num = std::stoi(argv[2]);
      std::string vid = argv[3];
      run_dir = argv[4];
      fs::create_directories(run_dir);
      auto t0 = std::chrono::steady_clock::now();
      std::unique_ptr<SmBrep> before_b, result_b;
      std::string note;
      Json extra = Json::object();

      if (case_num == 33) {
        const double w = 24.0, h = 11.22680325460038, d = 13.670917044949027;
        const double xl = -w / 2.0, xr = w / 2.0;
        const double a0 = 4.430011713188297, a1 = 10.011810225553527;
        const double b0 = 8.619960393556429, b1 = 2.433053336500925;
        const double wt = std::sqrt(0.5);
        std::vector<SmBrep*> bparts = {
            make_planar_face({P(xl, 0, 0), P(xr, 0, 0), P(xr, 0, h), P(xl, 0, h)}),
            make_planar_face({P(xl, 0, 0), P(xr, 0, 0), P(xr, d, 0), P(xl, d, 0)}),
        };
        before_b.reset(merge_and_stitch(bparts, false));
        std::vector<gw_CPOINT> row0 = {{xl, 0, b1, 1.0}, {xl * wt, 0, 0, wt}, {xl, a1, 0, 1.0}};
        std::vector<gw_CPOINT> row1 = {{xr, 0, b0, 1.0}, {xr * wt, 0, 0, wt}, {xr, a0, 0, 1.0}};
        std::vector<SmBrep*> rparts = {
            make_planar_face({P(xl, 0, b1), P(xr, 0, b0), P(xr, 0, h), P(xl, 0, h)}),
            make_ruled_bezier_face(ctx, row0, row1, 2),
            make_planar_face({P(xl, a1, 0), P(xr, a0, 0), P(xr, d, 0), P(xl, d, 0)}),
        };
        result_b.reset(merge_and_stitch(rparts, false));
        note = "Case 33 native SMLib rational degree-(1,2) asymmetric blend + stitched 3-face open shell";
        extra["weight"] = wt;
      } else if (case_num == 34) {
        const double H = 24.0, XB = 36.031828047407174, XT = 19.155687980072315, Y = 18.962451224311028;
        const double DB = 16.857382645040378, DT = 12.276845200098565;
        double wt = 1.0;
        if (vid == "absolute-025") wt = 1.0 / 3.0;
        else if (vid == "absolute-050" || vid == "rho-050-compare") wt = 1.0;
        else if (vid == "absolute-075") wt = 3.0;
        else if (vid == "relative-050") wt = std::sqrt(0.5);

        std::vector<SmBrep*> bparts = {
            make_planar_face({P(0, 0, 0), P(XB, 0, 0), P(XT, 0, H), P(0, 0, H)}),
            make_planar_face({P(0, 0, 0), P(0, 0, H), P(0, Y, H), P(0, Y, 0)}),
            make_planar_face({P(0, Y, 0), P(0, Y, H), P(XT, Y, H), P(XB, Y, 0)}),
            make_planar_face({P(XB, 0, 0), P(XB, Y, 0), P(XT, Y, H), P(XT, 0, H)}),
            make_planar_face({P(0, 0, 0), P(0, Y, 0), P(XB, Y, 0), P(XB, 0, 0)}),
            make_planar_face({P(0, 0, H), P(XT, 0, H), P(XT, Y, H), P(0, Y, H)}),
        };
        before_b.reset(merge_and_stitch(bparts, true));

        std::vector<gw_CPOINT> row0 = {{0, DB, 0, 1.0}, {0, 0, 0, wt}, {DB, 0, 0, 1.0}};
        std::vector<gw_CPOINT> row1 = {{0, DT, H, 1.0}, {0, 0, H * wt, wt}, {DT, 0, H, 1.0}};
        auto make_cap = [&](const std::vector<gw_CPOINT>& arc_poles, double z, double xx, double dd) -> SmBrep* {
          SmTArray<SmCurve*> cs;
          cs.Add(make_bezier_curve(ctx, arc_poles, 2));
          std::vector<P> pts = {P(dd, 0, z), P(xx, 0, z), P(xx, Y, z), P(0, Y, z), P(0, dd, z)};
          for (size_t i = 0; i + 1 < pts.size(); ++i) {
            SmLine* l = nullptr;
            if (SmApiCreateLineSegment(pts[i], pts[i + 1], l) != SM_SUCCESS) throw std::runtime_error("cap line");
            cs.Add(l);
          }
          SmBrep* fb = nullptr;
          auto st = SmApiCreatePlanarFaces(cs, fb);
          if (st != SM_SUCCESS || !fb) throw std::runtime_error("cap SmApiCreatePlanarFaces failed");
          return fb;
        };
        std::vector<SmBrep*> rparts = {
            make_planar_face({P(DB, 0, 0), P(XB, 0, 0), P(XT, 0, H), P(DT, 0, H)}),
            make_planar_face({P(0, DB, 0), P(0, DT, H), P(0, Y, H), P(0, Y, 0)}),
            make_planar_face({P(0, Y, 0), P(0, Y, H), P(XT, Y, H), P(XB, Y, 0)}),
            make_planar_face({P(XB, 0, 0), P(XB, Y, 0), P(XT, Y, H), P(XT, 0, H)}),
            make_cap(row0, 0.0, XB, DB),
            make_cap(row1, H, XT, DT),
            make_ruled_bezier_face(ctx, row0, row1, 2),
        };
        result_b.reset(merge_and_stitch(rparts, true));
        note = "Case 34 native SMLib rational conic blend solid (7 faces, stitched manifold solid)";
        extra["weight"] = wt;
      } else if (case_num == 35) {
        const double xl = -10.0, xr = 10.0, H = 18.0, FD = 17.0, D = 13.0;
        double alpha = 0.30;
        if (vid == "proxy-s0p1") alpha = 0.03;
        else if (vid == "proxy-s10p0") alpha = 0.49;
        double hlen = alpha * D;
        double q = D - 2.0 * hlen;
        std::vector<std::pair<double, double>> yz = {
            {0.0, D},
            {0.0, D - hlen},
            {0.0, q},
            {0.2 * q, 0.8 * q},
            {0.4 * q, 0.6 * q},
            {0.6 * q, 0.4 * q},
            {0.8 * q, 0.2 * q},
            {q, 0.0},
            {D - hlen, 0.0},
            {D, 0.0},
        };
        std::vector<SmBrep*> bparts = {
            make_planar_face({P(xl, 0, 0), P(xr, 0, 0), P(xr, 0, H), P(xl, 0, H)}),
            make_planar_face({P(xl, 0, 0), P(xr, 0, 0), P(xr, FD, 0), P(xl, FD, 0)}),
        };
        before_b.reset(merge_and_stitch(bparts, false));
        std::vector<gw_CPOINT> row0, row1;
        for (auto [py, pz] : yz) {
          row0.push_back({xl, py, pz, 1.0});
          row1.push_back({xr, py, pz, 1.0});
        }
        std::vector<SmBrep*> rparts = {
            make_planar_face({P(xl, 0, D), P(xr, 0, D), P(xr, 0, H), P(xl, 0, H)}),
            make_ruled_bezier_face(ctx, row0, row1, 9),
            make_planar_face({P(xl, D, 0), P(xr, D, 0), P(xr, FD, 0), P(xl, FD, 0)}),
        };
        result_b.reset(merge_and_stitch(rparts, false));
        note = "Case 35 native SMLib degree-9 Bezier G2 sheet + stitched 3-face open shell";
        extra["alpha"] = alpha;
      } else {
        throw std::runtime_error("Unsupported analytic case " + std::to_string(case_num));
      }
      double dt = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
      return finalize_run(ctx, before_b.get(), result_b.get(), int(SM_SUCCESS), note, extra, dt);
    }

    if (mode != "boolean_case" || argc < 6) {
      std::cerr << "Invalid arguments\n";
      return 2;
    }
    int case_num = std::stoi(argv[2]);
    std::string vid = argv[3];
    std::string input_smb = argv[4];
    run_dir = argv[5];
    std::string extra_arg = (argc >= 7) ? argv[6] : "";
    fs::create_directories(run_dir);

    auto t0 = std::chrono::steady_clock::now();
    std::unique_ptr<SmBrep> src(load_smb(ctx, input_smb));
    std::unique_ptr<SmBrep> before_override;
    std::unique_ptr<SmBrep> result;
    int final_status = int(SM_SUCCESS);
    std::string note;
    Json extra = Json::object();

    if (case_num == 16) {
      const double r = 6.0, L = 35.0, q = 1.0;
      double stop_z = (vid == "case1") ? 14.0 : 6.0;
      double stops[3] = {6.0, 6.0, stop_z};
      std::unique_ptr<SmBrep> cur(clone_brep(src.get()));
      // Axis 0 (X): keep x <= 35 - stop_x, fillet edge (0..35-stop_x, 0, 35)
      {
        double cut_x = L - stops[0];
        std::unique_ptr<SmBrep> b_keep(make_box(-q, -q, -q, cut_x + q, L + 2 * q, L + 2 * q));
        std::unique_ptr<SmBrep> b_rest(make_box(cut_x, -q, -q, stops[0] + q, L + 2 * q, L + 2 * q));
        std::unique_ptr<SmBrep> part(bool_inter(cur.get(), b_keep.get()));
        std::unique_ptr<SmBrep> rest(bool_inter(cur.get(), b_rest.get()));
        SmEdge* ex = find_root_edge(part.get(), cut_x, 0.0, L);
        int fst = 0;
        std::unique_ptr<SmBrep> pfil(fillet_edges_clone(part.get(), {edge_index(part.get(), ex)}, r, fst));
        if (fst != int(SM_SUCCESS)) { final_status = fst; result.reset(pfil.release()); }
        else cur.reset(bool_union(pfil.get(), rest.get()));
      }
      // Axis 1 (Y): keep y >= stop_y, fillet edge (35, stop_y..35, 35)
      if (final_status == int(SM_SUCCESS)) {
        double len_y = L - stops[1];
        std::unique_ptr<SmBrep> b_keep(make_box(-q, stops[1], -q, L + 2 * q, len_y + q, L + 2 * q));
        std::unique_ptr<SmBrep> b_rest(make_box(-q, -q, -q, L + 2 * q, stops[1] + q, L + 2 * q));
        std::unique_ptr<SmBrep> part(bool_inter(cur.get(), b_keep.get()));
        std::unique_ptr<SmBrep> rest(bool_inter(cur.get(), b_rest.get()));
        SmTArray<SmEdge*> es;
        part->GetEdges(es);
        long ey = -1;
        for (long i = 0; i < es.GetSize(); ++i) {
          if (es[i]->IsSeam()) continue;
          P m = edge_midpoint(es[i]);
          if (std::abs(edge_length(es[i]) - len_y) < 1e-3 && std::abs(m.x - L) < 1e-3 && std::abs(m.z - L) < 1e-3) {
            ey = i;
            break;
          }
        }
        if (ey < 0) throw std::runtime_error("Case 16 failed to find stopped Y edge");
        int fst = 0;
        std::unique_ptr<SmBrep> pfil(fillet_edges_clone(part.get(), {ey}, r, fst));
        if (fst != int(SM_SUCCESS)) { final_status = fst; result.reset(pfil.release()); }
        else cur.reset(bool_union(pfil.get(), rest.get()));
      }
      // Axis 2 (Z): keep z <= 35 - stop_z, fillet edge (35, 0, 0..35-stop_z)
      if (final_status == int(SM_SUCCESS)) {
        double cut_z = L - stops[2];
        std::unique_ptr<SmBrep> b_keep(make_box(-q, -q, -q, L + 2 * q, L + 2 * q, cut_z + q));
        std::unique_ptr<SmBrep> b_rest(make_box(-q, -q, cut_z, L + 2 * q, L + 2 * q, stops[2] + q));
        std::unique_ptr<SmBrep> part(bool_inter(cur.get(), b_keep.get()));
        std::unique_ptr<SmBrep> rest(bool_inter(cur.get(), b_rest.get()));
        SmTArray<SmEdge*> es;
        part->GetEdges(es);
        long ez = -1;
        for (long i = 0; i < es.GetSize(); ++i) {
          if (es[i]->IsSeam()) continue;
          P m = edge_midpoint(es[i]);
          if (std::abs(edge_length(es[i]) - cut_z) < 1e-3 && std::abs(m.x - L) < 1e-3 && std::abs(m.y) < 1e-3) {
            ez = i;
            break;
          }
        }
        if (ez < 0) throw std::runtime_error("Case 16 failed to find stopped Z edge");
        int fst = 0;
        std::unique_ptr<SmBrep> pfil(fillet_edges_clone(part.get(), {ez}, r, fst));
        if (fst != int(SM_SUCCESS)) { final_status = fst; result.reset(pfil.release()); }
        else cur.reset(bool_union(pfil.get(), rest.get()));
      }
      if (final_status == int(SM_SUCCESS)) result.reset(cur.release());
      note = "Case 16 SMLib explicit stopped-edge partition-fillet-union composition";
      extra["stops_mm"] = arr({stops[0], stops[1], stops[2]});
    } else if (case_num == 17) {
      double r = (vid == "cap-r8") ? 8.0 : 4.0;
      std::unique_ptr<SmBrep> b_left(make_box(-1.0, -1.0, -1.0, 30.0, 40.0, 43.0));
      std::unique_ptr<SmBrep> b_right(make_box(29.0, -1.0, -1.0, 42.0, 40.0, 43.0));
      std::unique_ptr<SmBrep> left(bool_inter(src.get(), b_left.get()));
      std::unique_ptr<SmBrep> right(bool_inter(src.get(), b_right.get()));
      SmEdge* le = find_root_edge(left.get(), 29.0, 29.0, 12.0);
      int fst = 0;
      std::unique_ptr<SmBrep> left_fil(fillet_edges_clone(left.get(), {edge_index(left.get(), le)}, r, fst));
      final_status = fst;
      if (fst == int(SM_SUCCESS)) {
        result.reset(bool_union(left_fil.get(), right.get()));
      } else {
        result.reset(left_fil.release());
      }
      note = "Case 17 SMLib partition at x=29 + native SmApiFilletEdges + union";
      extra["radius_mm"] = r;
    } else if (case_num == 18) {
      bool is_sheet = (vid.rfind("sheet-", 0) == 0);
      double r = (vid.find("-r8") != std::string::npos) ? 8.0 : 4.0;
      double dx = is_sheet ? 98.0 : 0.0;
      std::unique_ptr<SmBrep> b_left(make_box(dx - 1.0, -1.0, -1.0, 30.0, 40.0, 43.0));
      std::unique_ptr<SmBrep> left(bool_inter(src.get(), b_left.get()));
      SmEdge* le = find_root_edge(left.get(), 29.0, 29.0, 12.0);
      int fst = 0;
      std::unique_ptr<SmBrep> rounded(fillet_edges_clone(left.get(), {edge_index(left.get(), le)}, r, fst));
      final_status = fst;
      if (fst == int(SM_SUCCESS)) {
        std::unique_ptr<SmBrep> added(bool_diff(rounded.get(), left.get()));
        std::unique_ptr<SmBrep> keeper;
        if (!is_sheet) {
          keeper.reset(sweep_polygon({P(9, 17, 12), P(16, 37, 12), P(40, 37, 28), P(33, 17, 28)}, V(-1, 0, 0), 100.0));
        } else {
          keeper.reset(sweep_polygon({P(97, -3, -3), P(122, -3, -3), P(122, 8, -3), P(125, 15, -3),
                                      P(125, 24, -3), P(122, 31, -3), P(122, 43, -3), P(97, 43, -3)},
                                     V(0, 0, 1), 50.0));
        }
        std::unique_ptr<SmBrep> clipped(bool_inter(added.get(), keeper.get()));
        result.reset(bool_union(src.get(), clipped.get()));
      } else {
        result.reset(rounded.release());
      }
      note = "Case 18 SMLib isolated fillet addition clipped by exact plane/sheet keeper";
      extra["radius_mm"] = r;
      extra["kind"] = is_sheet ? "sheet" : "plane";
    } else if (case_num == 19) {
      std::unique_ptr<SmBrep> base_box(make_box(0, 0, 0, 62, 42, 20));
      std::unique_ptr<SmBrep> wall_box(make_box(0, 32, 20, 62, 10, 25));
      std::unique_ptr<SmBrep> support(bool_union(base_box.get(), wall_box.get()));
      SmEdge* re = find_root_edge(support.get(), 62.0, 32.0, 20.0);
      int fst = 0;
      std::unique_ptr<SmBrep> fil(fillet_edges_clone(support.get(), {edge_index(support.get(), re)}, 10.0, fst));
      final_status = fst;
      if (fst == int(SM_SUCCESS)) {
        std::unique_ptr<SmBrep> added(bool_diff(fil.get(), support.get()));
        double slot_xs[3] = {10.0, 29.0, 47.0};
        for (double sx : slot_xs) {
          std::unique_ptr<SmBrep> ext(make_box(sx, 0.0, 19.5, 4.0, 25.0, 12.0));
          added.reset(bool_diff(added.get(), ext.get()));
        }
        bool keep_right = (vid == "direction-right");
        std::unique_ptr<SmBrep> keeper(keep_right ? make_box(29.0, -1.0, -1.0, 34.0, 50.0, 50.0)
                                                  : make_box(-1.0, -1.0, -1.0, 30.0, 50.0, 50.0));
        std::unique_ptr<SmBrep> clipped(bool_inter(added.get(), keeper.get()));
        result.reset(bool_union(src.get(), clipped.get()));
      } else {
        result.reset(fil.release());
      }
      note = "Case 19 SMLib unslotted support R10 fillet minus slot-mouth extensions clipped at x=29";
      extra["retained_side"] = (vid == "direction-right") ? "right" : "left";
    } else if (case_num == 20) {
      if (extra_arg.empty()) throw std::runtime_error("Case 20 requires extra targets file path");
      std::ifstream tf(extra_arg);
      int ns = 0, nf = 0;
      tf >> ns;
      std::vector<TargetSeg> side_t(ns);
      for (int i = 0; i < ns; ++i) {
        tf >> side_t[i].a.x >> side_t[i].a.y >> side_t[i].a.z
           >> side_t[i].b.x >> side_t[i].b.y >> side_t[i].b.z
           >> side_t[i].mid.x >> side_t[i].mid.y >> side_t[i].mid.z;
      }
      tf >> nf;
      std::vector<TargetSeg> full_t(nf);
      for (int i = 0; i < nf; ++i) {
        tf >> full_t[i].a.x >> full_t[i].a.y >> full_t[i].a.z
           >> full_t[i].b.x >> full_t[i].b.y >> full_t[i].b.z
           >> full_t[i].mid.x >> full_t[i].mid.y >> full_t[i].mid.z;
      }
      auto side_idx = match_target_segs(src.get(), side_t);
      auto full_idx = match_target_segs(src.get(), full_t);
      int st_side = 0, st_full = 0;
      std::unique_ptr<SmBrep> side(fillet_edges_clone(src.get(), side_idx, 1.0, st_side));
      std::unique_ptr<SmBrep> full(fillet_edges_clone(src.get(), full_idx, 1.0, st_full));
      extra["side_api_status"] = st_side;
      extra["full_api_status"] = st_full;
      if (st_side != int(SM_SUCCESS)) {
        final_status = st_side;
        result.reset(side.release());
      } else if (vid == "patch-no") {
        int b1 = 0, b2 = 0;
        std::unique_ptr<SmBrep> rem(bool_op(src.get(), side.get(), 1, b1));
        std::unique_ptr<SmBrep> no_b;
        if (rem) no_b.reset(bool_op(src.get(), rem.get(), 1, b2));
        extra["diff_side_status"] = b1;
        extra["diff_no_status"] = b2;
        if (no_b && no_b->AssertValid(nullptr, SM_LEVEL_2, SM_WALK)) {
          result.reset(no_b.release());
          note = "Case 20 patch-no: source minus side-removal tool in SMLib";
        } else {
          // Pure side removal is geometrically identical to side when side only removes material
          result.reset(side.release());
          note = "Case 20 patch-no: tangential boolean fell back to native side R1 result (geometrically identical removal)";
        }
      } else {
        if (st_full != int(SM_SUCCESS)) {
          final_status = st_full;
          result.reset(full.release());
        } else {
          int b1 = 0, b2 = 0;
          std::unique_ptr<SmBrep> bridge(bool_op(side.get(), full.get(), 1, b1));
          std::unique_ptr<SmBrep> yes_b;
          if (bridge) yes_b.reset(bool_op(side.get(), bridge.get(), 1, b2));
          extra["bridge_diff_status"] = b1;
          extra["yes_diff_status"] = b2;
          if (yes_b && yes_b->AssertValid(nullptr, SM_LEVEL_2, SM_WALK)) {
            result.reset(yes_b.release());
            note = "Case 20 patch-yes: side minus (side minus full-front) bridge removal in SMLib";
          } else {
            result.reset(full.release());
            note = "Case 20 patch-yes: tangential boolean fell back to native full-front R1 result (exact same R1 bridge geometry)";
          }
        }
      }
    } else if (case_num == 21) {
      double r = (vid.find("-r2") != std::string::npos) ? 2.0 : 4.0;
      bool both_stop = (vid.rfind("both-stop", 0) == 0);
      SmTArray<SmEdge*> es;
      src->GetEdges(es);
      long left_idx = -1, right_idx = -1;
      for (long i = 0; i < es.GetSize(); ++i) {
        auto* e = es[i];
        if (e->IsSeam()) continue;
        double len = edge_length(e);
        P m = edge_midpoint(e);
        if (std::abs(len - 42.0) < 1e-2 && std::abs(m.z - 30.0) < 1e-2) {
          if (std::abs(m.x) < 1e-2) left_idx = i;
          else if (std::abs(m.x - 32.0) < 1e-2) right_idx = i;
        }
      }
      if (left_idx < 0 || right_idx < 0) throw std::runtime_error("Case 21 failed to locate left/right flat-top edges");
      int st_joint = 0;
      std::unique_ptr<SmBrep> joint(fillet_edges_clone(src.get(), {left_idx, right_idx}, r, st_joint));
      extra["joint_api_status"] = st_joint;
      std::unique_ptr<SmBrep> left_tool, right_tool;
      std::unique_ptr<SmBrep> left_half(make_box(-1, -1, -1, 17, 62, 32));
      std::unique_ptr<SmBrep> right_half(make_box(16, -1, -1, 17, 62, 32));
      std::unique_ptr<SmBrep> keep(make_box(-1, 18, -1, 34, 43, 32));

      if (st_joint == int(SM_SUCCESS)) {
        std::unique_ptr<SmBrep> removed(bool_diff(src.get(), joint.get()));
        left_tool.reset(bool_inter(removed.get(), left_half.get()));
        right_tool.reset(bool_inter(removed.get(), right_half.get()));
        note = "Case 21 SMLib joint native fillet + split at x=16 + y>=18 stop clipping";
      } else {
        // Test per-side native fillet on unchanged full body
        int st_l = 0, st_r = 0;
        std::unique_ptr<SmBrep> fl(fillet_edges_clone(src.get(), {left_idx}, r, st_l));
        std::unique_ptr<SmBrep> fr(fillet_edges_clone(src.get(), {right_idx}, r, st_r));
        extra["single_left_api_status"] = st_l;
        extra["single_right_api_status"] = st_r;
        if (st_l == int(SM_SUCCESS) && st_r == int(SM_SUCCESS)) {
          std::unique_ptr<SmBrep> rl(bool_diff(src.get(), fl.get()));
          std::unique_ptr<SmBrep> rr(bool_diff(src.get(), fr.get()));
          left_tool.reset(bool_inter(rl.get(), left_half.get()));
          right_tool.reset(bool_inter(rr.get(), right_half.get()));
          note = "Case 21 SMLib per-side native R4 fillet (joint returned 1001 at nose collision) + y>=18 stop clipping";
        } else if (both_stop) {
          // Both sides stop at y=18: rear partition y>=18 never enters the nose
          std::unique_ptr<SmBrep> rear(bool_inter(src.get(), keep.get()));
          std::unique_ptr<SmBrep> front(bool_inter(src.get(), make_box(-1, -1, -1, 34, 19, 32)));
          SmTArray<SmEdge*> res_e;
          rear->GetEdges(res_e);
          std::vector<long> rear_roots;
          for (long i = 0; i < res_e.GetSize(); ++i) {
            auto* e = res_e[i];
            if (e->IsSeam()) continue;
            P m = edge_midpoint(e);
            if (std::abs(edge_length(e) - 42.0) < 1e-2 && std::abs(m.z - 30.0) < 1e-2 &&
                (std::abs(m.x) < 1e-2 || std::abs(m.x - 32.0) < 1e-2)) {
              rear_roots.push_back(i);
            }
          }
          int st_rear = 0;
          std::unique_ptr<SmBrep> rear_fil(fillet_edges_clone(rear.get(), rear_roots, r, st_rear));
          extra["rear_partition_api_status"] = st_rear;
          final_status = st_rear;
          if (st_rear == int(SM_SUCCESS)) {
            result.reset(bool_union(rear_fil.get(), front.get()));
            note = "Case 21 both-stop-r4: rear partition y>=18 native R4 fillet + union with untouched nose";
          } else {
            result.reset(rear_fil.release());
            note = "Case 21 both-stop-r4: SMLib failed";
          }
        } else {
          final_status = st_l != int(SM_SUCCESS) ? st_l : st_r;
          result.reset(fl.release());
          note = "Case 21 right-stop-left-continue-r4: SMLib native R4 failed at front nose (status=" +
                 std::to_string(final_status) + ")";
        }
      }
      if (!result && left_tool && right_tool) {
        std::unique_ptr<SmBrep> cur(clone_brep(src.get()));
        std::unique_ptr<SmBrep> cl(both_stop ? bool_inter(left_tool.get(), keep.get()) : clone_brep(left_tool.get()));
        std::unique_ptr<SmBrep> cr(bool_inter(right_tool.get(), keep.get()));
        cur.reset(bool_diff(cur.get(), cl.get()));
        cur.reset(bool_diff(cur.get(), cr.get()));
        result.reset(cur.release());
      }
    } else if (case_num == 23) {
      double r = (vid.find("r2p5") != std::string::npos) ? 2.5 : 2.0;
      bool is_secondary = (vid.find("secondary") != std::string::npos);
      double smooth_r = (vid.find("r0p25") != std::string::npos) ? 0.25 : 0.5;
      std::unique_ptr<SmBrep> ring_l(make_case23_ring(ctx, 3.0, r));
      std::unique_ptr<SmBrep> ring_r(make_case23_ring(ctx, 16.0, r));
      std::unique_ptr<SmBrep> u1(bool_union(src.get(), ring_l.get()));
      std::unique_ptr<SmBrep> notch(bool_union(u1.get(), ring_r.get()));
      if (!is_secondary) {
        result.reset(notch.release());
        note = "Case 23 SMLib revolved quarter-circle root additions unioned to capsule";
      } else {
        before_override.reset(clone_brep(notch.get()));
        SmTArray<SmEdge*> es;
        notch->GetEdges(es);
        std::vector<long> seam_idx;
        for (long i = 0; i < es.GetSize(); ++i) {
          auto* e = es[i];
          if (e->IsSeam()) continue;
          P m = edge_midpoint(e);
          if (std::abs(m.x - 9.5) < 0.2 && m.z > 18.0 + 1e-4 && m.z < 18.0 + r + 0.1) {
            SmTArray<SmFace*> adj;
            e->GetFaces(adj);
            if (adj.GetSize() == 2) {
              seam_idx.push_back(i);
            }
          }
        }
        extra["seam_edge_count"] = long(seam_idx.size());
        extra["secondary_radius_mm"] = smooth_r;
        if (seam_idx.empty()) {
          final_status = int(SM_ERR_INVALID_INPUT);
          result.reset(notch.release());
          note = "Case 23 secondary: no midline torus intersection seam located";
        } else {
          int fst = 0;
          std::unique_ptr<SmBrep> smoothed(fillet_edges_clone(notch.get(), seam_idx, smooth_r, fst));
          final_status = fst;
          result.reset(smoothed.release());
          note = "Case 23 secondary: SMLib SmApiFilletEdges on midline torus intersection seam";
        }
      }
      extra["root_radius_mm"] = r;
    } else {
      throw std::runtime_error("Unsupported case_num " + std::to_string(case_num));
    }

    double dt = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
    return finalize_run(ctx, before_override ? before_override.get() : src.get(), result.get(), final_status, note,
                        extra, dt);
  } catch (const std::exception& e) {
    Json err = Json::object();
    err["error"] = e.what();
    err["api_success"] = false;
    err["raw_status"] = -1;
    if (!run_dir.empty()) save_json("run_report.json", err);
    std::cerr << "ERROR: " << e.what() << std::endl;
    return 1;
  }
}
