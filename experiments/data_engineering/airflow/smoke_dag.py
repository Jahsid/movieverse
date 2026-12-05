from airflow.sdk import dag, task


@dag(dag_id="movieverse_environment_smoke", schedule=None, catchup=False)
def environment_smoke():
    @task
    def verify_fixture():
        rows = ((1, 5), (2, 3), (1, 4))
        result = {"ratings": len(rows), "rating_sum": sum(row[1] for row in rows)}
        if result != {"ratings": 3, "rating_sum": 12}:
            raise ValueError("Smoke fixture validation failed")
        return result

    verify_fixture()


environment_smoke()
