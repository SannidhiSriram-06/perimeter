import { Pool } from 'pg';

export interface DirectoryService {
  id: string;
  name: string;
  owning_team_id: string;
  tier: string;
  skills: string[];
}

export interface DirectoryMember {
  user_id: string;
  team_id: string;
  name: string;
  seniority: string;
  skills: string[];
  telegram_chat_id: string | null;
  is_on_leave: boolean;
  on_call_status: boolean;
}

export interface RoutingDirectory {
  services: DirectoryService[];
  members: DirectoryMember[];
}

interface ServiceRow {
  id: string;
  name: string;
  owning_team_id: string | null;
  tier: string | null;
  skills: string[] | null;
}

interface MemberRow {
  user_id: string;
  team_id: string;
  name: string | null;
  seniority: string | null;
  skills: string[] | null;
  telegram_chat_id: string | null;
  is_on_leave: boolean | null;
  on_call_status: boolean | null;
}

/** Reads the live service catalog and team member roster from Postgres. */
export async function loadRoutingDirectory(pool: Pool): Promise<RoutingDirectory> {
  const [servicesRes, membersRes] = await Promise.all([
    pool.query<ServiceRow>(
      `SELECT id, name, owning_team_id, tier, skills
         FROM services
        WHERE owning_team_id IS NOT NULL AND owning_team_id <> ''
        ORDER BY id`,
    ),
    pool.query<MemberRow>(
      `SELECT tm.user_id, tm.team_id, u.name, tm.seniority, tm.skills,
              tm.telegram_chat_id, tm.is_on_leave, tm.on_call_status
         FROM team_members tm
         JOIN users u ON u.id = tm.user_id
        ORDER BY tm.team_id, tm.user_id`,
    ),
  ]);

  const services: DirectoryService[] = servicesRes.rows
    .filter((r): r is ServiceRow & { owning_team_id: string } => Boolean(r.owning_team_id))
    .map((r) => ({
      id: r.id,
      name: r.name,
      owning_team_id: r.owning_team_id,
      tier: r.tier ?? 'medium',
      skills: Array.isArray(r.skills) ? r.skills : [],
    }));

  const members: DirectoryMember[] = membersRes.rows.map((r) => ({
    user_id: r.user_id,
    team_id: r.team_id,
    name: r.name ?? '',
    seniority: r.seniority ?? 'mid',
    skills: Array.isArray(r.skills) ? r.skills : [],
    telegram_chat_id: r.telegram_chat_id ?? null,
    is_on_leave: Boolean(r.is_on_leave),
    on_call_status: Boolean(r.on_call_status),
  }));

  return { services, members };
}
