import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "../shared/base.css";
import "./shop.css";
import { Shop } from "./Shop";
import { OrderPage } from "./Order";

const m = location.pathname.match(/^\/o\/([A-Za-z0-9_-]{20,64})/);
createRoot(document.getElementById("root")!).render(
  <StrictMode>{m ? <OrderPage token={m[1]} /> : <Shop />}</StrictMode>,
);
