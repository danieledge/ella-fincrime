/** The people the offline mock can act as, so a screen can be tried with each role. The server is the one that decides in real mode. */
export type MockRole = 'viewer' | 'investigator' | 'approver' | 'admin';

export interface MockWho {
  subject: string;
  roles: string[];
}

// The names match the people the mock discovery records: the run is started by mock-admin, mapping
// decisions are made by mock-user and the version is approved by mock-approver.
export const MOCK_WHO: Record<MockRole, MockWho> = {
  viewer: { subject: 'mock-viewer', roles: ['viewer'] },
  investigator: { subject: 'mock-user', roles: ['investigator'] },
  approver: { subject: 'mock-approver', roles: ['investigator', 'approver'] },
  admin: { subject: 'mock-admin', roles: ['admin'] },
};

export const MOCK_ROLES = Object.keys(MOCK_WHO) as MockRole[];
export type WhoFn = () => MockWho;
export const adminWho: WhoFn = () => MOCK_WHO.admin;

export const isAdmin = (w: MockWho) => w.roles.includes('admin');
export const isApprover = (w: MockWho) => w.roles.includes('approver');
export const isInvestigator = (w: MockWho) => w.roles.some((r) => r === 'investigator' || r === 'admin');
