import { CaseScreen } from "@/components/CaseScreen";

export default async function CasePage({ params }: PageProps<"/cases/[caseId]">) {
  const { caseId } = await params;
  return <CaseScreen caseId={decodeURIComponent(caseId)} />;
}
