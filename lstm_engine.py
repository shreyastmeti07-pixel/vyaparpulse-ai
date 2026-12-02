import numpy as np

try:
    import torch
    import torch.nn as nn
    TORCH_AVAILABLE = True
except ImportError:
    TORCH_AVAILABLE = False


if TORCH_AVAILABLE:
    class DemandLSTM(nn.Module):
        def __init__(self, input_size=1, hidden_size=16, num_layers=1):
            super().__init__()
            self.lstm = nn.LSTM(input_size, hidden_size, num_layers, batch_first=True)
            self.fc = nn.Linear(hidden_size, 1)

        def forward(self, x):
            out, _ = self.lstm(x)
            return self.fc(out[:, -1, :])


class LSTMForecaster:
    def __init__(self):
        self.trained_models = {}

    def predict_item_demand(self, product_id: int, history: list, current_stock: int) -> dict:
        clean = [float(x) for x in (history or []) if x is not None and float(x) >= 0]
        n = len(clean)

        # Honest fallback to Simple Moving Average when history is too short (< 7 days)
        if n < 7:
            if n == 0:
                pred_qty = 1.0
                confidence_pct = 25.0
                confidence_label = "Low"
                method = "No Sales History Yet"
            else:
                pred_qty = round(max(1.0, float(np.mean(clean))), 1)
                confidence_pct = round(35.0 + n * 7.5, 1)
                confidence_label = "Low" if n < 4 else "Medium"
                method = f"Simple Moving Average ({n}d data)"

            days_left = round(current_stock / pred_qty, 1) if pred_qty > 0 else 99.0
            recommended_reorder = max(0, int(np.ceil(pred_qty * 3)) - current_stock)
            return {
                "predicted_tomorrow": pred_qty,
                "days_until_stockout": days_left,
                "recommended_reorder": recommended_reorder,
                "confidence_pct": confidence_pct,
                "confidence_label": confidence_label,
                "forecast_method": method,
                "is_fallback": True,
            }

        seq = clean[-7:]
        arr = np.array(seq, dtype=np.float32)
        min_v, max_v = float(arr.min()), float(arr.max())
        mean_v = float(arr.mean())
        std_v = float(arr.std())
        cv = (std_v / mean_v) if mean_v > 0 else 0.0

        if TORCH_AVAILABLE and max_v > min_v:
            norm = (arr - min_v) / (max_v - min_v)
            X = torch.tensor(norm[:-1].reshape(1, 6, 1), dtype=torch.float32)
            y = torch.tensor([[norm[-1]]], dtype=torch.float32)

            if product_id not in self.trained_models:
                torch.manual_seed(42)
                model = DemandLSTM()
                optimizer = torch.optim.Adam(model.parameters(), lr=0.05)
                loss_fn = nn.MSELoss()
                for _ in range(40):
                    optimizer.zero_grad()
                    loss = loss_fn(model(X), y)
                    loss.backward()
                    optimizer.step()
                self.trained_models[product_id] = model

            model = self.trained_models[product_id]
            with torch.no_grad():
                next_in = torch.tensor(norm[1:].reshape(1, 6, 1), dtype=torch.float32)
                pred_norm = float(model(next_in).item())
            pred_qty = round(max(1.0, pred_norm * (max_v - min_v) + min_v), 1)
            confidence_pct = round(max(62.0, min(94.0, 92.0 - cv * 28.0)), 1)
            confidence_label = "High" if confidence_pct >= 80.0 else "Medium"
            method = "7-Day Trend (PyTorch LSTM)"
            is_fallback = False
        else:
            pred_qty = round(max(1.0, mean_v), 1)
            confidence_pct = 74.0 if max_v == min_v else 68.0
            confidence_label = "Medium"
            method = "Simple Moving Average"
            is_fallback = True

        days_left = round(current_stock / pred_qty, 1) if pred_qty > 0 else 99.0
        target_3day_stock = int(np.ceil(pred_qty * 3))
        recommended_reorder = max(0, target_3day_stock - current_stock)

        return {
            "predicted_tomorrow": pred_qty,
            "days_until_stockout": days_left,
            "recommended_reorder": recommended_reorder,
            "confidence_pct": confidence_pct,
            "confidence_label": confidence_label,
            "forecast_method": method,
            "is_fallback": is_fallback,
        }


lstm_forecaster = LSTMForecaster()
