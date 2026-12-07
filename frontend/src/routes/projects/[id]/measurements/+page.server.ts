import type { PageServerLoad } from './$types';
import { redirect } from '@sveltejs/kit';
import { base } from '$app/paths';
export const load: PageServerLoad = ({ params }) => {
  redirect(308, `${base}/projects/${encodeURIComponent(params.id)}/batches`);
};
