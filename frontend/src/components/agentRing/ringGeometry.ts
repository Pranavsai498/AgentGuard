import type { RingTopology } from "./ringTypes";

export interface RingPoint {
  role: string;
  x: number;
  y: number;
  angleRad: number;
}

export interface TopologyEdge {
  id: string;
  from: string;
  to: string;
  pathD: string;
}

/**
 * Place 3 to 8 agents evenly on a circle using trigonometry.
 * Starts at -90 deg (top center) and proceeds clockwise.
 */
export function computeAgentPositions(
  roles: readonly string[],
  cx: number,
  cy: number,
  radius: number,
): RingPoint[] {
  const safeRoles = roles.slice(0, 8);
  const count = Math.max(1, safeRoles.length);
  return safeRoles.map((role, idx) => {
    const angleRad = -Math.PI / 2 + (2 * Math.PI * idx) / count;
    return {
      role,
      x: Number((cx + radius * Math.cos(angleRad)).toFixed(2)),
      y: Number((cy + radius * Math.sin(angleRad)).toFixed(2)),
      angleRad,
    };
  });
}

/**
 * Build curved or straight SVG path strings for Linear, Star, and Mesh topologies.
 */
export function buildTopologyEdges(
  points: readonly RingPoint[],
  cx: number,
  cy: number,
  topology: RingTopology,
): TopologyEdge[] {
  const edges: TopologyEdge[] = [];
  if (points.length < 2) return edges;

  if (topology === "linear") {
    for (let i = 0; i < points.length - 1; i += 1) {
      const a = points[i];
      const b = points[i + 1];
      // Gentle outward arc so linear handoff order is visually obvious around the ring.
      const midX = (a.x + b.x) / 2;
      const midY = (a.y + b.y) / 2;
      const ctrlX = cx + (midX - cx) * 1.18;
      const ctrlY = cy + (midY - cy) * 1.18;
      edges.push({
        id: `lin-${a.role}-${b.role}`,
        from: a.role,
        to: b.role,
        pathD: `M ${a.x} ${a.y} Q ${ctrlX.toFixed(2)} ${ctrlY.toFixed(2)} ${b.x} ${b.y}`,
      });
    }
    return edges;
  }

  if (topology === "star") {
    const hub = points[0];
    for (let i = 1; i < points.length; i += 1) {
      const spoke = points[i];
      edges.push({
        id: `star-${hub.role}-${spoke.role}`,
        from: hub.role,
        to: spoke.role,
        pathD: `M ${hub.x} ${hub.y} L ${spoke.x} ${spoke.y}`,
      });
    }
    return edges;
  }

  // Mesh: chords connecting every unique pair of agents.
  for (let i = 0; i < points.length; i += 1) {
    for (let j = i + 1; j < points.length; j += 1) {
      const a = points[i];
      const b = points[j];
      edges.push({
        id: `mesh-${a.role}-${b.role}`,
        from: a.role,
        to: b.role,
        pathD: `M ${a.x} ${a.y} L ${b.x} ${b.y}`,
      });
    }
  }
  return edges;
}

/**
 * Compute radial spoke path from an agent node to the center AgentGuard core.
 */
export function buildSpokeToCore(point: RingPoint, cx: number, cy: number): string {
  return `M ${point.x} ${point.y} L ${cx} ${cy}`;
}

/**
 * Build a readable SVG path showing a packet passing THROUGH the center core.
 */
export function buildPacketThroughCorePoints(
  from: RingPoint,
  to: RingPoint | null,
  cx: number,
  cy: number,
): Array<{ x: number; y: number }> {
  if (!to) return [{ x: from.x, y: from.y }, { x: cx, y: cy }];
  return [
    { x: from.x, y: from.y },
    { x: cx, y: cy },
    { x: to.x, y: to.y },
  ];
}
