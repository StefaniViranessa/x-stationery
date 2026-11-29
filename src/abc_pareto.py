import numpy as np
import pandas as pd

CLASS_A_THRESHOLD = 80.0
CLASS_B_THRESHOLD = 95.0


def assign_abc_class(cumulative_percentage: pd.Series) -> pd.Series:
    """kelas abc berdasarkan persentase kumulatif pendapatan."""
    conditions = [
        cumulative_percentage <= CLASS_A_THRESHOLD,
        cumulative_percentage <= CLASS_B_THRESHOLD,
    ]
    classes = np.select(conditions, ["A", "B"], default="C")
    return pd.Series(classes, index=cumulative_percentage.index)


def calculate_abc_pareto(transactions: pd.DataFrame) -> pd.DataFrame:
    """
    input : data transaksi (Product_ID, Product_Name_Clean, Item_Revenue,
            Quantity_Clean).
    output: satu baris per produk induk beserta pendapatan, persentase
            kumulatif, dan ABC_Class.
    """
    total_revenue = transactions["Item_Revenue"].sum()

    # total pendapatan dan kuantitas per produk induk
    products = transactions.groupby("Product_ID").agg(
        Product_Name_Clean=("Product_Name_Clean", "first"),
        Total_Revenue=("Item_Revenue", "sum"),
        Total_Quantity_Sold=("Quantity_Clean", "sum"),
    )
    products = products.reset_index()

    # diurutkan dari pendapatan tertinggi; pendapatan sama diurutkan menurut Product_ID
    products = products.sort_values(
        ["Total_Revenue", "Product_ID"],
        ascending=[False, True],
        ignore_index=True,
    )

    # persentase kontribusi pendapatan tiap produk terhadap total pendapatan
    products["Revenue_Percentage"] = products["Total_Revenue"] / total_revenue * 100

    # persentase kumulatif pendapatan
    products["Cumulative_Revenue_Percentage"] = products["Revenue_Percentage"].cumsum()

    # klasifikasi abc: <= 80% kelas A, > 80% s.d. 95% kelas B, > 95% kelas C
    products["ABC_Class"] = assign_abc_class(products["Cumulative_Revenue_Percentage"])

    return products


if __name__ == "__main__":
    import os
    import sys

    project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, project_root)
    from src.data_cleaning import load_staging

    result = calculate_abc_pareto(load_staging())
    summary = result.groupby("ABC_Class").agg(
        Produk=("Product_ID", "count"),
        Pendapatan=("Total_Revenue", "sum"),
    )
    print(summary)
