pub mod other;

pub fn fee(total: i64) -> i64 {
    if total >= 10000 {
        0
    } else {
        990
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn small_orders_pay() {
        assert_eq!(super::fee(1), 990);
    }
}
