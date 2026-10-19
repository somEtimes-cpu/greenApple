import { AuthView } from "../auth-view";

export const dynamic = "force-dynamic";
export default function Login() {
  return <AuthView route="login" />;
}
