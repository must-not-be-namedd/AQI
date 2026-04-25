import streamlit as st
import pandas as pd
import plotly.express as px
import seaborn as sns
import matplotlib.pyplot as plt
from pymongo import MongoClient
import os

st.set_page_config(page_title="AQI Dashboard", layout="wide")

# ---------------- MongoDB Setup (Optional) ----------------
MONGO_URI = os.getenv("MONGO_URI")
collection = None
client = None

if MONGO_URI:
    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=2000)
        client.admin.command('ping')
        db = client["aqi_db"]
        collection = db["analysis_logs"]
        st.sidebar.success("MongoDB connected!")
    except Exception as e:
        st.sidebar.warning(f"Failed to connect to MongoDB: {e}. Running in local mode.")
else:
    st.sidebar.info("MongoDB URI missing. Running without DB.")

st.title("🌍 Air Quality Intelligence Dashboard")

# ---------------- LOAD DATA ----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_FILE = os.path.join(BASE_DIR, "data", "INDIA_AQI_COMPLETE_20251126.csv")

@st.cache_data(show_spinner=False)
def load_data(file_path):
    try:
        if not os.path.exists(file_path):
            return None

        df = pd.read_csv(
            file_path,
            usecols=[
                "City", "Datetime", "Latitude", "Longitude", "US_AQI",
                "PM2_5_ugm3", "PM10_ugm3", "NO2_ugm3", "Temp_2m_C",
                "Humidity_Percent", "CO_ugm3"
            ]
        )
        
        df["Datetime"] = pd.to_datetime(df["Datetime"])

        # Reduce size: Max 50000 rows as requested
        if len(df) > 50000:
            df = df.sample(n=50000, random_state=42)

        # Reduce memory usage
        df["US_AQI"] = df["US_AQI"].astype("float32")
        df["PM2_5_ugm3"] = df["PM2_5_ugm3"].astype("float32")
        df["PM10_ugm3"] = df["PM10_ugm3"].astype("float32")
        
        return df
    except Exception as e:
        st.error(f"Error loading data: {e}")
        return None

with st.spinner("Loading dataset..."):
    df = load_data(DATA_FILE)

if df is None:
    st.error(f"Dataset not found at {DATA_FILE}. Please ensure the file is present.")
    st.stop()

st.sidebar.write("✅ Data loaded successfully")

# ---------------- SIDEBAR ----------------
st.sidebar.header("Filters")

cities = st.sidebar.multiselect(
    "Select Cities",
    df["City"].unique(),
    default=[df["City"].unique()[0]] if len(df["City"].unique()) > 0 else []
)

# Date input fix - force it to have a valid two-date range
min_date = df["Datetime"].min().date()
max_date = df["Datetime"].max().date()
date_range = st.sidebar.date_input(
    "Date Range",
    value=(min_date, max_date),
    min_value=min_date,
    max_value=max_date
)

if isinstance(date_range, tuple) and len(date_range) != 2:
    st.sidebar.warning("Please select a complete start and end date.")
    st.stop()
elif not isinstance(date_range, tuple):
    st.sidebar.warning("Please select a complete start and end date.")
    st.stop()

# Safe filtering
try:
    filtered = df[
        (df["City"].isin(cities)) &
        (df["Datetime"].dt.date >= date_range[0]) &
        (df["Datetime"].dt.date <= date_range[1])
    ]
except Exception as e:
    st.error(f"Error filtering data: {e}")
    st.stop()

if filtered.empty:
    st.warning("No data available for the selected filters.")
    st.stop()

# ---------------- KPI ROW ----------------
st.subheader("📊 Key Metrics")

col1, col2, col3, col4 = st.columns(4)
col1.metric("Avg AQI", round(filtered["US_AQI"].mean(), 2))
col2.metric("Max AQI", int(filtered["US_AQI"].max()))
col3.metric("Min AQI", int(filtered["US_AQI"].min()))
col4.metric("Cities Selected", len(cities))

# ---------------- TABS ----------------
tab1, tab2, tab3, tab4 = st.tabs([
    "📈 Trends",
    "🔥 Analysis",
    "🌍 Map",
    "🧠 Insights"
])

# ================= TAB 1 =================
with tab1:
    st.subheader("AQI Trend Over Time")
    trend = filtered.groupby(filtered["Datetime"].dt.date)["US_AQI"].mean().reset_index()
    fig = px.line(trend, x="Datetime", y="US_AQI", template="plotly_white")
    fig.update_layout(height=400)
    st.plotly_chart(fig, use_container_width=True)

    # Peak hours
    st.subheader("AQI by Hour of Day")
    filtered_hour = filtered.copy()
    filtered_hour["Hour"] = filtered_hour["Datetime"].dt.hour
    hour_avg = filtered_hour.groupby("Hour")["US_AQI"].mean().reset_index()
    fig2 = px.line(hour_avg, x="Hour", y="US_AQI", template="plotly_white")
    st.plotly_chart(fig2, use_container_width=True)

# ================= TAB 2 =================
with tab2:
    st.subheader("Advanced Analysis")
    colA, colB = st.columns(2)

    with colA:
        st.write("### Correlation Heatmap")
        corr = filtered[[
            "US_AQI", "PM2_5_ugm3", "PM10_ugm3", "NO2_ugm3", "Temp_2m_C", "Humidity_Percent"
        ]].corr()
        fig_corr, ax = plt.subplots(figsize=(6, 5))
        sns.heatmap(corr, annot=True, cmap="coolwarm", fmt=".2f", ax=ax, cbar=False)
        st.pyplot(fig_corr)

    with colB:
        st.write("### AQI: Month vs Hour Heatmap")
        pivot = filtered.pivot_table(
            values="US_AQI",
            index=filtered["Datetime"].dt.month,
            columns=filtered["Datetime"].dt.hour,
            aggfunc="mean"
        )
        if not pivot.empty:
            fig_heat, ax2 = plt.subplots(figsize=(6, 5))
            sns.heatmap(pivot, cmap="Reds", ax=ax2, cbar=True)
            ax2.set_xlabel("Hour of Day")
            ax2.set_ylabel("Month")
            st.pyplot(fig_heat)
        else:
            st.info("Not enough data to calculate Month vs Hour heatmap.")

# ================= TAB 3 =================
with tab3:
    st.subheader("🌍 AQI Map (Intensity View)")
    map_df = df.dropna(subset=["Latitude", "Longitude", "US_AQI"]).copy()
    
    # Map limits - optimize map to max 1000 points
    pt_sample = min(1000, len(map_df))
    map_df_sample = map_df.sample(pt_sample, random_state=42)
    map_df_sample["AQI_scaled"] = map_df_sample["US_AQI"]

    fig_map = px.scatter_mapbox(
        map_df_sample,
        lat="Latitude",
        lon="Longitude",
        color="AQI_scaled",
        size="AQI_scaled",
        color_continuous_scale=[
            (0.0, "green"), (0.25, "yellow"), (0.5, "orange"), 
            (0.75, "red"), (1.0, "darkred")
        ],
        range_color=(0, 300),
        mapbox_style="open-street-map",
        zoom=4,
        hover_name="City"
    )
    st.plotly_chart(fig_map, use_container_width=True)

# ================= TAB 4 =================
with tab4:
    st.subheader("Smart Insights")

    threshold = filtered["US_AQI"].mean() + 2 * filtered["US_AQI"].std()
    anomalies = filtered[filtered["US_AQI"] > threshold]
    st.write(f"⚠️ **Extreme Pollution Events (>{round(threshold, 1)} AQI)**: {len(anomalies)}")

    if st.button("💾 Save Analysis Settings"):
        if collection is not None:
            try:
                collection.insert_one({
                    "cities": cities,
                    "avg_aqi": float(filtered["US_AQI"].mean()),
                    "max_aqi": int(filtered["US_AQI"].max()),
                    "min_aqi": int(filtered["US_AQI"].min()),
                    "timestamp": str(pd.Timestamp.now())
                })
                st.success("Analysis settings saved to MongoDB successfully!")
            except Exception as e:
                st.error(f"Failed to save to MongoDB: {e}")
        else:
            st.warning("MongoDB is not connected. Data could not be saved.")

    # ---------------- AUTO INSIGHTS ----------------
    st.write("### 📌 Key Findings")
    
    col_insight1, col_insight2 = st.columns(2)
    
    with col_insight1:
        most_polluted = filtered.groupby("City")["US_AQI"].mean().idxmax()
        cleanest = filtered.groupby("City")["US_AQI"].mean().idxmin()
        avg_aqi = filtered["US_AQI"].mean()
        
        st.write(f"🔴 Most polluted city (in selection): **{most_polluted}**")
        st.write(f"🟢 Least polluted city (in selection): **{cleanest}**")
        
        if avg_aqi > 150:
            st.error("🚨 Air quality is unhealthy overall")
        elif avg_aqi > 100:
            st.warning("⚠️ Air quality is moderate")
        else:
            st.success("✅ Air quality is good")
            
    with col_insight2:
        try:
            corr_val = filtered[["US_AQI", "PM2_5_ugm3"]].corr().iloc[0,1]
            if pd.notna(corr_val):
                st.write(f"📊 PM2.5 correlation with AQI: **{round(corr_val, 2)}**")
                if corr_val > 0.7:
                    st.info("💡 PM2.5 strongly drives AQI levels")
                else:
                    st.info("💡 Multiple pollutants contribute significantly to AQI")
            else:
                st.info("⚠️ Not enough variance to calculate PM2.5 correlation.")
        except:
            st.info("⚠️ Not enough data variance to calculate PM2.5 correlation.")

    # ---------------- TOP POLLUTION EVENTS ----------------
    st.subheader("⚠️ Top Pollution Events (Selection)")
    top_events = filtered.sort_values("US_AQI", ascending=False).head(10)
    st.dataframe(top_events[["City", "Datetime", "US_AQI", "PM2_5_ugm3", "PM10_ugm3"]].reset_index(drop=True), use_container_width=True)

    # ---------------- COMPARISON MODE ----------------
    st.subheader("🏙️ City Comparison Mode")
    col_c1, col_c2 = st.columns(2)
    available_cities = df["City"].unique()
    with col_c1:
        city1 = st.selectbox("City 1", available_cities, index=0)
    with col_c2:
        city2_index = 1 if len(available_cities) > 1 else 0
        city2 = st.selectbox("City 2", available_cities, index=city2_index)
        
    df_compare = df[df["City"].isin([city1, city2])]
    if not df_compare.empty:
        fig_comp = px.line(
            df_compare,
            x="Datetime",
            y="US_AQI",
            color="City",
            title="City Comparison Trends (Entire Dataset)",
            template="plotly_white"
        )
        st.plotly_chart(fig_comp, use_container_width=True)

    # ---------------- POLLUTANT CONTRIBUTION ----------------
    st.subheader("🏭 Average Pollutant Levels")
    pollutants = ["PM2_5_ugm3", "PM10_ugm3", "NO2_ugm3", "CO_ugm3"]
    try:
        avg_pollutants = filtered[pollutants].mean().reset_index()
        avg_pollutants.columns = ["Pollutant", "Average Load (ug/m3)"]
        
        fig_bar = px.bar(
            avg_pollutants, 
            x="Pollutant", 
            y="Average Load (ug/m3)",
            color="Pollutant",
            template="plotly_white"
        )
        st.plotly_chart(fig_bar, use_container_width=True)
    except:
        st.info("No sufficient data for pollutant breakdown.")

st.markdown("---")
st.caption("Air Quality Intelligence Dashboard • Built with Streamlit")
