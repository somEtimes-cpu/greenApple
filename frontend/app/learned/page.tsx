import { Rules } from "../../features/learned/rules";
import { Mappings } from "../../features/learned/mappings";
import { Merchants } from "../../features/learned/merchants";

export default function LearnedPage() {
  return (
    <div className="learned-view">
      <div className="page-title">
        <h1>Learned from you</h1>
      </div>
      <Rules />
      <Mappings />
      <Merchants />
    </div>
  );
}
